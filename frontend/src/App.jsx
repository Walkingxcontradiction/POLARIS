import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  MapContainer,
  TileLayer,
  ImageOverlay,
  CircleMarker,
  Marker,
  Tooltip,
  Popup,
  useMap,
  useMapEvents,
} from "react-leaflet";
import L from "leaflet";
import SnowLayer from "./SnowLayer.jsx";
import Telemetry from "./Telemetry.jsx";
import TopNav, { VIEWS } from "./TopNav.jsx";
import ForecastView from "./views/ForecastView.jsx";
import SnowLabView from "./views/SnowLabView.jsx";
import DataView from "./views/DataView.jsx";
import DataTabView from "./views/DataTabView.jsx";
import RealSituationView from "./views/RealSituationView.jsx";
import CommandPalette from "./CommandPalette.jsx";
import ShortcutsDialog from "./ShortcutsDialog.jsx";
import Toast from "./Toast.jsx";
import { API_URL, extractError } from "./api.js";
import { hubColor, snowWord, delayColor, delayBandLabel, DELAY_STOPS, WALKED_COLOR } from "./ui.js";
import { gridBounds, snowOverlayUrl } from "./snowMask.js";
import { reliefOverlayUrl, EXAGGERATION_DEFAULT, EXAGGERATION_MIN, EXAGGERATION_MAX } from "./terrainRelief.js";
import { copyText, readScenarioFromUrl, scenarioUrl, writeScenarioToUrl } from "./urlState.js";
import { downloadFile, safeFilename, toCsv } from "./download.js";

/** localStorage key for the pinned comparison scenario. */
const PIN_KEY = "geoff.pinned.v1";

/** Safely read the pinned scenario written by an earlier visit. */
function readPinnedScenario() {
  try {
    const raw = window.localStorage.getItem(PIN_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    if (!p || typeof p !== "object") return null;
    if (!Number.isFinite(Number(p.eta_min)) || !Number.isFinite(Number(p.snowfall_cm))) return null;
    return p;
  } catch {
    return null;
  }
}

/** Point label for an arbitrary coordinate pair: reuse a preset name when it matches. */
function pointForCoords(lat, lng, fallbackLabel = "Shared point") {
  const preset = PRESETS.find(
    (p) => Math.abs(p.lat - lat) < 5e-5 && Math.abs(p.lng - lng) < 5e-5
  );
  if (preset) return { lat: preset.lat, lng: preset.lng, label: preset.name, presetId: preset.id };
  return { lat, lng, label: fallbackLabel, presetId: null };
}

/** Map opens centred on Gulmarg town. */
const MAP_CENTRE = [34.0484, 74.3805];
/** Slightly inside the area the backend accepts, so clicks do not fall outside it. */
const MAX_BOUNDS = [
  [33.92, 74.21],
  [34.27, 74.55],
];

/** Keyless satellite base map and the transparent road-name overlay on top of it. */
const SATELLITE_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const ROAD_OVERLAY_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}";

const PRESETS = [
  { id: "market", name: "Gulmarg Market", lat: 34.04897, lng: 74.39212, note: "Town centre · ~2,650 m" },
  { id: "gondola", name: "Gondola Phase 1", lat: 34.04564, lng: 74.38463, note: "G1 base station" },
  { id: "tangmarg", name: "Tangmarg Road Hairpins", lat: 34.053, lng: 74.4139, note: "Gulmarg–Tangmarg road" },
  { id: "apharwat", name: "Apharwat Ridge", lat: 34.02044, lng: 74.33699, note: "~4,140 m · off the drivable network" },
];


/** Per-leg route styles: driven on open road, walked, or the final approach to the pin. */
const LEG_STYLE = {
  vehicle: {
    color: "#8fd0e6",
    weight: 5,
    dashArray: "10 7",
    lineCap: "round",
    lineJoin: "round",
    className: "route-glow",
    interactive: false,
  },
  foot: {
    color: "#e6b34a",
    weight: 5,
    dashArray: "1 9",
    lineCap: "round",
    lineJoin: "round",
    className: "route-foot",
    interactive: false,
  },
  approach: {
    color: "#f0c46b",
    weight: 3.5,
    dashArray: "1 7",
    lineCap: "round",
    lineJoin: "round",
    className: "route-approach",
    interactive: false,
  },
};
const LEG_LABEL = {
  vehicle: "Driven on open road",
  foot: "Walked (shut road class or off-road trail)",
  approach: "Walked approach to the pin",
};

const PIN_ICON = L.divIcon({
  className: "",
  html: '<div class="pin-mark"></div>',
  iconSize: [16, 16],
  iconAnchor: [8, 8],
});
const HUB_RING_ICON = L.divIcon({
  className: "",
  html: '<div class="hub-ring"></div>',
  iconSize: [36, 36],
  iconAnchor: [18, 18],
});
const ROAD_HEAD_ICON = L.divIcon({
  className: "",
  html: '<div class="road-head"></div>',
  iconSize: [11, 11],
  iconAnchor: [6, 6],
});

const VIEW_IDS = VIEWS.map((v) => v.id);

function readView() {
  const h = window.location.hash.replace(/^#/, "").toLowerCase();
  return VIEW_IDS.includes(h) ? h : "overview";
}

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

function MapControls({ map, point }) {
  return (
    <div className="pointer-events-auto absolute right-3 top-10 z-[850] flex flex-col divide-y divide-white/10 overflow-hidden rounded-lg border border-white/10 bg-[#0c1526]/85 shadow-sheet backdrop-blur-md lg:bottom-3 lg:left-3 lg:right-auto lg:top-auto lg:flex-row lg:divide-x lg:divide-y-0">
      <button
        type="button"
        onClick={() => map?.zoomIn()}
        aria-label="Zoom in"
        className="grid h-9 w-9 place-items-center font-mono text-[15px] leading-none text-ink transition hover:bg-white/10"
      >
        +
      </button>
      <button
        type="button"
        onClick={() => map?.zoomOut()}
        aria-label="Zoom out"
        className="grid h-9 w-9 place-items-center font-mono text-[15px] leading-none text-ink transition hover:bg-white/10"
      >
        −
      </button>
      <button
        type="button"
        onClick={() => map?.flyTo([point.lat, point.lng], Math.max(map.getZoom(), 14), { duration: 0.8 })}
        aria-label="Centre on the selected point"
        className="grid h-9 w-9 place-items-center font-mono text-[8px] font-semibold uppercase tracking-[0.08em] text-ink transition hover:bg-white/10"
        title="Centre on the pin"
      >
        Pin
      </button>
    </div>
  );
}

function HubLayer({ hubs, assigned, onSimulate }) {
  return (
    <>
      {hubs.map((h) => {
        const isAssigned = Boolean(assigned && assigned.id === h.id);
        return (
          <CircleMarker
            key={h.id}
            center={[h.lat, h.lng]}
            radius={isAssigned ? 7.5 : 4.5}
            pathOptions={{
              color: "#070c18",
              weight: isAssigned ? 2 : 1,
              fillColor: hubColor(h.type),
              fillOpacity: 0.95,
            }}
          >
            <Tooltip direction="top" offset={[0, -6]} className="hub-tooltip" opacity={1}>
              {h.name} · {h.type}
            </Tooltip>
            <Popup>
              <div className="min-w-[200px] font-sans text-ink">
                <div className="font-display text-base font-semibold leading-tight">{h.name}</div>
                <div className="mt-0.5 font-mono text-[9px] uppercase tracking-[0.12em] text-ink-mute">
                  {h.type}
                  {h.elevation_m != null ? ` · ${Math.round(h.elevation_m)} m` : ""}
                </div>
                <div className="mt-1.5 text-[11px] text-ink-soft">
                  OSM {h.osm_id} · <span className="text-signal">{h.operational_status}</span>
                </div>
                <button
                  type="button"
                  onClick={() => onSimulate(h.lat, h.lng)}
                  className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
                >
                  Simulate here
                </button>
              </div>
            </Popup>
          </CircleMarker>
        );
      })}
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

/** Split route_coords into consecutive legs of the same kind (vehicle / foot / approach). */
function buildLegs(result) {
  const coords = result?.route_coords || [];
  if (coords.length < 2) return [];
  const kinds = Array.isArray(result?.route_legs) ? result.route_legs : [];
  const fallback = result.off_road_rescue || result.eta_mode !== "vehicle" ? "foot" : "vehicle";
  const legs = [];
  for (let i = 0; i < coords.length - 1; i++) {
    const kind = LEG_STYLE[kinds[i]] ? kinds[i] : fallback;
    const a = coords[i];
    const b = coords[i + 1];
    const last = legs[legs.length - 1];
    if (last && last.kind === kind) last.positions.push(b);
    else legs.push({ kind, positions: [a, b] });
  }
  return legs;
}

/**
 * The route the map draws: the recommended care route (from the hospital the
 * ranking chose to the pin) when the backend returned one, otherwise the
 * dispatch route to the fastest responder.
 */
function drawnRoute(result) {
  if (result?.care_route && Array.isArray(result.care_route.route_coords)) return result.care_route;
  return result;
}

/**
 * Merge consecutive route segments that share a delay colour + leg kind into
 * runs, so the whole route is a handful of polylines rather than one per edge.
 * Returns null when per-segment delay data is not available.
 */
function buildDelayLines(result, route) {
  const coords = route?.route_coords || [];
  const segs = route?.delay_segments || result?.route_delay_segments;
  if (coords.length < 2 || !Array.isArray(segs) || segs.length < coords.length - 1) return null;
  const groups = [];
  for (let i = 0; i < coords.length - 1; i++) {
    const seg = segs[i];
    if (!seg) return null;
    const color = delayColor(seg);
    const kind =
      seg.leg === "approach"
        ? "approach"
        : seg.leg === "foot"
          ? seg.road_class === "trail"
            ? "trail"
            : "walked"
          : "drive";
    const key = `${kind}|${color}`;
    const last = groups[groups.length - 1];
    if (last && last.key === key) {
      last.positions.push(coords[i + 1]);
      last.segs.push(seg);
    } else {
      groups.push({ key, kind, color, positions: [coords[i], coords[i + 1]], segs: [seg] });
    }
  }
  return groups;
}

function delayLineStyle(kind, color) {
  if (kind === "drive") {
    return { color, weight: 6, opacity: 0.96, lineCap: "round", lineJoin: "round" };
  }
  if (kind === "walked") {
    return { color, weight: 6, opacity: 0.96, dashArray: "2 9", lineCap: "round", lineJoin: "round" };
  }
  if (kind === "trail") {
    return { color, weight: 4, opacity: 0.9, dashArray: "1 7", lineCap: "round", lineJoin: "round" };
  }
  return { color, weight: 3, opacity: 0.9, dashArray: "1 6", lineCap: "round", lineJoin: "round" };
}

function delayTooltipHtml(group) {
  const segs = group.segs || [];
  const km = segs.reduce((a, s) => a + (Number(s.length_m) || 0), 0) / 1000;
  const base = segs.reduce((a, s) => a + (Number(s.base_min) || 0), 0);
  const snow = segs.reduce((a, s) => a + (Number(s.snow_min) || 0), 0);
  const added = Math.max(0, snow - base);
  const top = segs[0] || {};
  const label = top.road_class_label || "Road";
  const band = delayBandLabel(top);
  const speeds =
    top.speed_clear_kph != null && top.speed_snow_kph != null
      ? `${Math.round(top.speed_clear_kph)} → ${Math.round(top.speed_snow_kph)} km/h`
      : null;
  return (
    `<strong>${label}</strong><br/>` +
    `${band} · ${km.toFixed(2)} km${speeds ? ` · ${speeds}` : ""}<br/>` +
    `clear ${base.toFixed(1)} min → snow ${snow.toFixed(1)} min (+${added.toFixed(1)} min)`
  );
}

/**
 * Per-leg or per-segment route lines. Drawn imperatively with L.polyline
 * because Leaflet only applies a path's `className` when the layer is created
 * (react-leaflet passes styles through setStyle, which ignores it), and the leg
 * animation depends on that class. With `showDelay` on, every segment of the
 * route is coloured by its modelled snow delay and hovering a stretch shows
 * its clear vs snow time; with it off, the route falls back to the dashed
 * drive / dotted walk leg styles.
 */
function RouteLayer({ result, showDelay = true }) {
  const map = useMap();
  const route = useMemo(() => drawnRoute(result), [result]);
  const legs = useMemo(() => buildLegs(route), [route]);
  const delayLines = useMemo(
    () => (showDelay ? buildDelayLines(result, route) : null),
    [result, route, showDelay]
  );
  const head =
    result?.off_road_rescue && result.off_road_details && result.off_road_details.road_head
      ? result.off_road_details.road_head
      : null;

  useEffect(() => {
    if (!map || legs.length === 0) return undefined;
    const lines = [];
    const add = (positions, opts, tooltip) => {
      const line = L.polyline(positions, { pane: "overlayPane", interactive: Boolean(tooltip), ...opts });
      if (tooltip) {
        line.bindTooltip(tooltip, {
          direction: "top",
          sticky: true,
          className: "hub-tooltip",
          opacity: 1,
        });
      }
      line.addTo(map);
      lines.push(line);
    };

    if (delayLines && delayLines.length > 0) {
      // Dark casing under the coloured stretches keeps them legible on imagery.
      for (const g of delayLines) {
        if (g.kind === "drive" || g.kind === "walked") {
          add(g.positions, { color: "#04101f", weight: g.kind === "drive" ? 10 : 9, opacity: 0.55, lineCap: "round", lineJoin: "round" });
        }
      }
      for (const g of delayLines) {
        add(g.positions, delayLineStyle(g.kind, g.color), delayTooltipHtml(g));
      }
    } else {
      for (const leg of legs) {
        add(leg.positions, LEG_STYLE[leg.kind]);
      }
    }
    return () => {
      for (const line of lines) line.remove();
    };
  }, [map, legs, delayLines]);

  if (!head) return null;
  return (
    <Marker position={[head.lat, head.lng]} icon={ROAD_HEAD_ICON} interactive={false} zIndexOffset={550}>
      <Tooltip direction="top" offset={[0, -8]} className="hub-tooltip" opacity={1}>
        Road head · {Math.round(head.elevation_m || 0)} m · foot approach starts here
      </Tooltip>
    </Marker>
  );
}

/** Clickable pink dots for the reference places (the same four as the presets). */
function PlaceLayer({ places, activeId, onPick }) {
  return (
    <>
      {places.map((p) => (
        <CircleMarker
          key={p.id}
          center={[p.lat, p.lng]}
          radius={activeId === p.id ? 6 : 4}
          pathOptions={{ color: "#070c18", weight: 1.5, fillColor: "#f472b6", fillOpacity: 0.95 }}
          eventHandlers={{
            click: (e) => {
              if (e.originalEvent) L.DomEvent.stopPropagation(e.originalEvent);
              onPick(p);
            },
          }}
        >
          <Tooltip direction="top" offset={[0, -6]} className="hub-tooltip" opacity={1}>
            {p.name} · {p.note}
          </Tooltip>
        </CircleMarker>
      ))}
    </>
  );
}

/** One row in the Layers panel: a pill switch, a colour dot, the label and an optional count. */
function LayerToggle({ label, hint, color, on, onToggle, count }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={`${label} layer`}
      title={hint || label}
      onClick={onToggle}
      className="flex w-full items-center gap-2 rounded-md px-1.5 py-[5px] text-left transition hover:bg-white/[0.05]"
    >
      <span
        className={`relative inline-block h-[16px] w-[30px] shrink-0 rounded-full transition ${
          on ? "bg-glacier/80 shadow-[0_0_10px_rgba(56,189,248,0.45)]" : "bg-[#2c3850]"
        }`}
        aria-hidden="true"
      >
        <span
          className={`absolute top-[3px] h-[10px] w-[10px] rounded-full transition-all duration-150 ${
            on ? "left-[17px] bg-[#67e8f9]" : "left-[3px] bg-[#93a4bd]"
          }`}
        />
      </span>
      <span
        className="h-[7px] w-[7px] shrink-0 rounded-full"
        style={{ background: color, opacity: on ? 1 : 0.4 }}
        aria-hidden="true"
      />
      <span className={`min-w-0 flex-1 truncate text-[11.5px] font-medium leading-tight ${on ? "text-[#e3ecf8]" : "text-[#8494ab]"}`}>
        {label}
      </span>
      {count != null && (
        <span className="shrink-0 font-mono text-[8.5px] text-[#6b7d96]" aria-hidden="true">
          {count}
        </span>
      )}
    </button>
  );
}

/**
 * The glass "LAYERS" panel over the map. Every switch and slider here only
 * changes what the map draws — snow depth stays read-only on this view.
 */
function LayersPanel({
  layers,
  onToggle,
  healthCount,
  emergencyCount,
  exaggeration,
  onExaggeration,
  surfaceOpacity,
  onSurfaceOpacity,
  open,
  onToggleOpen,
}) {
  const exPct = ((exaggeration - EXAGGERATION_MIN) / (EXAGGERATION_MAX - EXAGGERATION_MIN)) * 100;
  return (
    <div className="flex flex-col items-start gap-2">
      <button
        type="button"
        aria-expanded={open}
        aria-label="Map layers"
        onClick={onToggleOpen}
        className={`sheet flex items-center gap-2 px-3 py-2 font-mono text-[9px] font-semibold uppercase tracking-[0.16em] transition ${
          open ? "text-white" : "text-[#b9c8dc] hover:text-white"
        }`}
      >
        <span className="flex flex-col gap-[3px]" aria-hidden="true">
          <span className="block h-[2px] w-3.5 rounded-full bg-glacier" />
          <span className="block h-[2px] w-3.5 rounded-full bg-glacier/70" />
          <span className="block h-[2px] w-3.5 rounded-full bg-glacier/45" />
        </span>
        Layers
        <span className="text-[8px] text-ink-mute" aria-hidden="true">
          {open ? "▾" : "▸"}
        </span>
      </button>
      {open && (
    <section className="sheet flex max-h-[calc(100svh-220px)] min-h-0 w-[212px] flex-col overflow-hidden" aria-label="Map layers">
      <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-2.5 pb-2.5 pt-2">
        <div className="flex flex-col">
          <LayerToggle
            label="Terrain surface"
            hint="Hillshade relief, elevation tint and 250 m contours from the elevation grid, laid over the satellite textures"
            color="#dbe5f3"
            on={layers.relief}
            onToggle={() => onToggle("relief")}
          />
          <LayerToggle
            label="Forecast snow cover"
            hint="Ground accumulation above the forecast snowline, scaled by the lying snow depth"
            color="#7dd3fc"
            on={layers.snow}
            onToggle={() => onToggle("snow")}
          />
          <LayerToggle
            label="Roads"
            hint="Road-name overlay tiles (Esri reference layer)"
            color="#fbbf24"
            on={layers.roads}
            onToggle={() => onToggle("roads")}
          />
          <LayerToggle
            label="Reference places"
            hint="The four reference places as pink dots — click a dot to pick it"
            color="#f472b6"
            on={layers.places}
            onToggle={() => onToggle("places")}
            count={PRESETS.length}
          />
          <LayerToggle
            label="Health facilities"
            hint="Hospitals and clinics from OpenStreetMap — community records, checked against OSM"
            color="#f59e0b"
            on={layers.health}
            onToggle={() => onToggle("health")}
            count={healthCount}
          />
          <LayerToggle
            label="Emergency services"
            hint="Police stations from OpenStreetMap — community records, checked against OSM"
            color="#38bdf8"
            on={layers.emergency}
            onToggle={() => onToggle("emergency")}
            count={emergencyCount}
          />
          <LayerToggle
            label="Falling snow"
            hint="Snowfall animation, clipped to ground above the forecast snowline"
            color="#f8fafc"
            on={layers.flakes}
            onToggle={() => onToggle("flakes")}
          />
          <LayerToggle
            label="Traffic delay on route"
            hint="Colour each road segment of the care route by its modelled snow delay (clear free-flow time vs snow time); hover a stretch for the numbers"
            color="#fb923c"
            on={layers.delay}
            onToggle={() => onToggle("delay")}
          />
        </div>

        <div className="mt-2 border-t border-white/10 pt-2.5">
          <div className="flex items-baseline justify-between gap-2 px-1.5">
            <label htmlFor="geoff-exaggeration" className="text-[10.5px] font-medium text-[#b9c8dc]">
              Vertical exaggeration
            </label>
            <span className="font-mono text-[9px] text-[#8fd8ff]">{exaggeration.toFixed(1)}×</span>
          </div>
          <input
            id="geoff-exaggeration"
            type="range"
            min={EXAGGERATION_MIN}
            max={EXAGGERATION_MAX}
            step="0.1"
            value={exaggeration}
            onChange={(e) => onExaggeration(Number(e.target.value))}
            className="glass-slider mt-1"
            style={{ "--pct": `${exPct}%` }}
            aria-label="Vertical exaggeration"
          />
        </div>

        <div className="mt-2.5 border-t border-white/10 pt-2.5">
          <div className="flex items-baseline justify-between gap-2 px-1.5">
            <label htmlFor="geoff-surface-opacity" className="text-[10.5px] font-medium text-[#b9c8dc]">
              Surface opacity
            </label>
            <span className="font-mono text-[9px] text-[#8fd8ff]">{Math.round(surfaceOpacity)}%</span>
          </div>
          <input
            id="geoff-surface-opacity"
            type="range"
            min="0"
            max="100"
            step="5"
            value={surfaceOpacity}
            onChange={(e) => onSurfaceOpacity(Number(e.target.value))}
            className="glass-slider mt-1"
            style={{ "--pct": `${surfaceOpacity}%` }}
            aria-label="Surface opacity"
          />
        </div>
      </div>
    </section>
      )}
    </div>
  );
}

/** "Reading this view" legend card: how the route, snow and dots on the map are drawn. */
function MapLegend({ snowlineM, snowPossible, result }) {
  const [open, setOpen] = useState(false);
  const snowText =
    snowPossible === true && snowlineM != null
      ? `Snow cover only above the ${Math.round(snowlineM).toLocaleString("en-GB")} m forecast snowline`
      : snowPossible === false
        ? "No snow forecast at any elevation right now — snow cover hidden"
        : "Forecast snowline loading…";
  const Row = ({ swatch, children }) => (
    <li className="flex items-start gap-2.5">
      <span className="mt-[5px] flex h-3 w-4 shrink-0 items-center justify-center" aria-hidden="true">
        {swatch}
      </span>
      <span className="min-w-0">{children}</span>
    </li>
  );
  const Dot = ({ color }) => <span className="h-[9px] w-[9px] rounded-full" style={{ background: color }} />;
  return (
    <section className="sheet pointer-events-auto p-1.5" aria-label="Reading this view">
      <button
        type="button"
        aria-expanded={open}
        aria-label="Reading this view"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-1.5 font-mono text-[8.5px] font-medium uppercase tracking-[0.22em] text-[#8ea2bd] transition hover:text-white"
      >
        Reading this view
        <span className="text-[8px] text-ink-mute" aria-hidden="true">
          {open ? "▾" : "▸"}
        </span>
      </button>
      {open && (
      <div className="px-2.5 pb-2.5 pt-1">
      <ul className="flex flex-col gap-1.5 text-[11.5px] leading-snug text-ink-soft">
        <Row
          swatch={
            <span className="flex h-[9px] w-4 overflow-hidden rounded-[2px]">
              {DELAY_STOPS.map((s) => (
                <span key={s.id} className="h-full flex-1" style={{ background: s.color }} />
              ))}
            </span>
          }
        >
          <span className="text-ink">Traffic delay on the route</span> — each road segment coloured by
          its modelled snow delay (no delay → over 5×). Hover a stretch for clear → snow minutes.
        </Row>
        <Row swatch={<span className="block w-4 border-t-[3px] border-dotted" style={{ borderColor: WALKED_COLOR }} />}>
          <span className="text-ink">Walked</span> — road class shut at this snow depth (magenta dotted)
        </Row>
        <Row swatch={<span className="block w-3 border-t-2 border-dotted border-[#cbd5e1]" />}>
          <span className="text-ink">Trail / approach</span> — thin dotted grey line walked at foot speed
        </Row>
        <Row swatch={<span className="block h-2.5 w-3.5 rounded-[2px] bg-[#eef4fa] ring-1 ring-glacier/50" />}>
          {snowText}
        </Row>
        <Row swatch={<Dot color="#f472b6" />}>
          Reference places — click a dot to pick it
        </Row>
        <Row swatch={<Dot color="#f59e0b" />}>
          Health facilities (hospital, clinic) — OSM community records, checked against OSM
        </Row>
        <Row swatch={<Dot color="#38bdf8" />}>
          Emergency services (police) — OSM community records, checked against OSM
        </Row>
        {result && (
          <Row swatch={<span className="block h-[9px] w-[9px] rotate-45 bg-[#f8fafc] ring-1 ring-[#070c18]" />}>
            Care route: recommended hospital/clinic → pin · ring marks the choice
          </Row>
        )}
      </ul>
      <p className="mt-2.5 border-t border-white/10 pt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.1em] text-[#71839c]">
        Simulation only · modelled delay, not live traffic · no live road closures (check trafficpolice.jk.gov.in/advisory.html) · free-flow assumptions
      </p>
      </div>
      )}
    </section>
  );
}

/* ====================================================================== */
/*  OVERVIEW                                                              */
/* ====================================================================== */

function Overview({
  point,
  snowfall,
  snowOrigin,
  realSnow,
  pickPoint,
  selectPreset,
  result,
  loading,
  error,
  retry,
  lastUpdated,
  hubs,
  metaError,
  retryMeta,
  forecast,
  forecastError,
  grid,
  flySeq,
  pinned,
  onPin,
  onUnpin,
  onOpenLab,
}) {
  const [map, setMap] = useState(null);
  const hasSnow = snowfall != null;
  const snowAt = realSnow?.time
    ? (() => {
        const d = new Date(`${realSnow.time}Z`);
        if (Number.isNaN(d.getTime())) return String(realSnow.time);
        const day = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
        const hm = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC" });
        return `${day}, ${hm} UTC`;
      })()
    : null;

  // ---- map layers (the glass Layers panel over the map) ----------------------
  // These only change what the map draws. Snow depth itself stays read-only here.
  const [layers, setLayers] = useState({
    relief: true,
    snow: true,
    roads: true,
    places: true,
    health: true,
    emergency: true,
    flakes: true,
    delay: true,
  });
  const [exaggeration, setExaggeration] = useState(EXAGGERATION_DEFAULT);
  const [surfaceOpacity, setSurfaceOpacity] = useState(100);
  const [layersOpen, setLayersOpen] = useState(false);
  const toggleLayer = useCallback((key) => setLayers((l) => ({ ...l, [key]: !l[key] })), []);

  // Health facilities (hospital, clinic) and emergency services (police) are
  // separate layers, both cut from the same OSM hub list (checked against OSM).
  const isEmergencyHub = (h) => /police|fire|emergency|rescue|ambulance/i.test(String(h?.type || ""));
  const healthHubs = useMemo(() => hubs.filter((h) => !isEmergencyHub(h)), [hubs]);
  const emergencyHubs = useMemo(() => hubs.filter((h) => isEmergencyHub(h)), [hubs]);

  // Create dedicated panes before any tile layer mounts so the relief shading
  // sits on the imagery, snow sits above both, and road names stay readable.
  const handleMapRef = useCallback((m) => {
    if (!m) return;
    for (const [name, z] of [
      ["relief", 340],
      ["snowground", 350],
      ["refroads", 390],
    ]) {
      if (!m.getPane(name)) {
        const p = m.createPane(name);
        p.style.zIndex = String(z);
        p.style.pointerEvents = "none";
      }
    }
    setMap(m);
  }, []);

  const shownResult = error ? null : result;
  // The ring on the map marks the hospital-choice recommendation (the
  // fastest responder stays available in the Emergency service tab).
  const assignedHub = shownResult?.recommended_care?.hub || shownResult?.nearest_hub || null;

  // ---- snow-on-map visuals --------------------------------------------------
  const t = Math.max(0, Math.min(1, (snowfall ?? 0) / 100));
  const extreme = (snowfall ?? 0) >= 100;
  const snowlineM = forecast?.available ? forecast.snowline_m : null;
  const snowPossible = forecast?.available ? Boolean(forecast.snow_possible) : null;
  // The satellite textures stay the base; grade them a touch darker and cooler
  // so the layered glass UI reads, and let snow mute them further.
  const mapFilter = `saturate(${(1.0 - t * 0.48).toFixed(2)}) brightness(${(0.94 - t * 0.2).toFixed(2)}) contrast(${(1.06 - t * 0.05).toFixed(2)})`;
  const groundOpacity = t <= 0 ? 0 : Math.min(0.92, 0.08 + t * 0.72 + (extreme ? 0.12 : 0));

  // Accumulation only where the terrain is above the forecast snowline.
  const overlayUrl = useMemo(
    () => (snowPossible === true ? snowOverlayUrl(grid, snowlineM) : null),
    [grid, snowlineM, snowPossible]
  );

  // Relief shade from the elevation grid (multiplied over the same satellite
  // textures). Recomputed only when the grid or the exaggeration changes.
  const reliefUrl = useMemo(
    () => (layers.relief ? reliefOverlayUrl(grid, exaggeration) : null),
    [grid, exaggeration, layers.relief]
  );

  return (
    <main className="relative flex min-h-0 flex-1 flex-col lg:h-full lg:flex-row lg:overflow-hidden">
      {/* ============================== MAP ============================== */}
      <div className="relative z-0 order-1 h-[52svh] min-h-[340px] w-full overflow-hidden bg-[#070c18] lg:order-2 lg:h-full lg:min-h-0 lg:w-auto lg:min-w-0 lg:flex-1">
        <div className="h-full w-full transition-[filter] duration-500" style={{ filter: mapFilter }}>
          <MapContainer
            ref={handleMapRef}
            center={MAP_CENTRE}
            zoom={14}
            minZoom={11}
            maxZoom={18}
            maxBounds={MAX_BOUNDS}
            maxBoundsViscosity={0.85}
            zoomControl={false}
            attributionControl={false}
            className="map-sat h-full w-full"
          >
            <TileLayer url={SATELLITE_TILES} maxZoom={18} maxNativeZoom={18} detectRetina={false} />
            {reliefUrl && (
              <ImageOverlay
                url={reliefUrl}
                bounds={gridBounds(grid)}
                opacity={surfaceOpacity / 100}
                pane="relief"
                interactive={false}
                zIndex={5}
                className="relief-layer"
              />
            )}
            {overlayUrl && layers.snow && (
              <ImageOverlay
                url={overlayUrl}
                bounds={gridBounds(grid)}
                opacity={groundOpacity}
                pane="snowground"
                interactive={false}
                zIndex={10}
              />
            )}
            {layers.roads && (
              <TileLayer
                pane="refroads"
                url={ROAD_OVERLAY_TILES}
                maxZoom={18}
                maxNativeZoom={18}
                opacity={0.82}
                detectRetina={false}
              />
            )}
            <ClickCatcher onPick={pickPoint} />
            <MapFly target={point} seq={flySeq} />
            {layers.places && (
              <PlaceLayer places={PRESETS} activeId={point.presetId} onPick={selectPreset} />
            )}
            {layers.health && (
              <HubLayer hubs={healthHubs} assigned={assignedHub} onSimulate={pickPoint} />
            )}
            {layers.emergency && (
              <HubLayer hubs={emergencyHubs} assigned={assignedHub} onSimulate={pickPoint} />
            )}
            <RouteLayer result={shownResult} showDelay={layers.delay} />
            <Marker position={[point.lat, point.lng]} icon={PIN_ICON} zIndexOffset={800}>
              <Tooltip direction="top" offset={[0, -12]} opacity={1} permanent className="coord-tooltip">
                <span className="font-mono text-[10px]">
                  {point.lat.toFixed(4)}, {point.lng.toFixed(4)}
                </span>
              </Tooltip>
            </Marker>
          </MapContainer>
        </div>
        <SnowLayer
          snowfall={layers.flakes ? snowfall : 0}
          snowlineM={snowlineM}
          grid={grid}
          snowPossible={snowPossible}
          map={map}
        />

        {/* top kicker strip: what the layers on this map actually are */}
        <div className="map-vignette pointer-events-none absolute inset-0 z-[840]" aria-hidden="true" />
        <div className="pointer-events-none absolute left-1/2 top-2.5 z-[846] flex max-w-[calc(100%-1rem)] -translate-x-1/2 items-center gap-x-2 overflow-hidden whitespace-nowrap rounded-full border border-white/10 bg-[#070c18]/80 px-3 py-1 font-mono text-[8px] font-medium uppercase tracking-[0.14em] text-[#9fb2cb] shadow-[0_10px_30px_-12px_rgba(0,0,0,0.9)] backdrop-blur-md">
          <span className="text-[#e2ebf7]">KangriNAV</span>
          <span className="text-[#54698a]" aria-hidden="true">|</span>
          <span>Gulmarg digital twin</span>
          <span className="hidden text-[#54698a] sm:inline" aria-hidden="true">|</span>
          <span className="hidden text-[#f0b45a] sm:inline">Snow: forecast-driven · simulation</span>
        </div>

        <MapControls map={map} point={point} />
      </div>

      {/* ============================== SIDE COLUMNS ============================== */}
      <div className="contents">
        {/* ---------- SCENARIO / CONTROLS ---------- */}
        <aside className="thin-scroll col-bg order-2 flex w-full flex-col gap-3 px-3 pt-3 sm:gap-3.5 sm:px-4 sm:pt-4 lg:order-1 lg:h-full lg:max-h-full lg:w-[300px] lg:shrink-0 lg:gap-2.5 lg:overflow-y-auto lg:border-r lg:border-white/[0.07] lg:p-3 xl:w-[316px] 2xl:w-[340px]">
          <header className="sheet relative overflow-hidden px-4 pb-4 pt-5">
            <span
              className="pointer-events-none absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r from-glacier via-[#818cf8] to-signal"
              aria-hidden="true"
            />
            <span
              className="pointer-events-none absolute -right-12 -top-16 h-40 w-40 rounded-full bg-glacier/20 blur-3xl"
              aria-hidden="true"
            />
            <p className="relative flex items-center gap-2 font-mono text-[8.5px] font-medium uppercase tracking-[0.2em] text-[#9ed9ff]">
              <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-glacier shadow-[0_0_8px_rgba(56,189,248,0.9)]" aria-hidden="true" />
              Gulmarg · Baramulla · Jammu &amp; Kashmir
            </p>
            <h1 className="relative mt-2.5 font-display text-[29px] font-semibold leading-[0.98] tracking-[-0.025em] text-white xl:text-[34px]">
              Snow &amp; the{" "}
              <span className="bg-gradient-to-r from-[#7dd3fc] to-[#38bdf8] bg-clip-text text-transparent">
                road to care
              </span>
            </h1>
            <p className="relative mt-2.5 max-w-[34ch] text-[12px] leading-relaxed text-ink-soft">
              Pick a point. Change the snow in Snow Lab. See what it does to the time help takes.
            </p>
            <div className="relative mt-3.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-1 border-t border-white/10 pt-2.5 font-mono text-[8px] font-medium uppercase tracking-[0.1em] text-ink-mute">
              <span className="flex items-center gap-1.5">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-moss" aria-hidden="true" />
                KangriNAV · winter emergency simulator
              </span>
              <span className="rounded-full border border-signal/40 bg-signal/10 px-2 py-0.5 text-signal">
                Simulation only
              </span>
            </div>
            {result?.contract && (
              <p
                className="relative mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute"
                data-core-provenance
              >
                Kangri Core {result.contract.core_version} · {result.contract.source_label} · model{" "}
                {result.contract.model_version}
                {result.contract.forecast?.fingerprint ? ` · forecast ${result.contract.forecast.fingerprint}` : ""}
                {result.contract.cached ? " · cached" : ""}
              </p>
            )}
          </header>

          <section className="sheet p-4">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="kicker text-ink-soft">01 — Where</h2>
              <span className="font-mono text-[10px] text-ink-mute">
                {point.lat.toFixed(4)}, {point.lng.toFixed(4)}
              </span>
            </div>
            <p className="mt-2 text-[12px] leading-snug text-ink-soft">
              <span className="font-semibold text-ink">{point.label}</span> · or click anywhere on the
              map.
            </p>
            <div className="mt-3 grid grid-cols-2 gap-1.5">
              {PRESETS.map((p) => {
                const active = point.presetId === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => selectPreset(p)}
                    className={`flex min-h-[56px] flex-col justify-between rounded-md border px-2.5 py-2 text-left transition ${
                      active
                        ? "border-glacier/60 bg-glacier/15 text-white shadow-[0_0_0_1px_rgba(56,189,248,0.25)]"
                        : "border-white/10 bg-white/[0.03] text-ink hover:border-white/25 hover:bg-white/[0.07]"
                    }`}
                  >
                    <span className="text-[11.5px] font-semibold leading-tight">{p.name}</span>
                    <span className={`mt-1 text-[9px] leading-tight ${active ? "text-[#9ed9ff]" : "text-ink-mute"}`}>
                      {p.note}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          <section className="sheet p-4">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="kicker text-ink-soft">02 — How much snow</h2>
              <span
                className={`font-mono text-[9px] font-medium uppercase tracking-[0.16em] ${
                  extreme ? "text-signal" : "text-ink-mute"
                }`}
              >
                {hasSnow ? snowWord(snowfall) : "Waiting for forecast"}
              </span>
            </div>
            <div className="mt-1 flex items-end gap-2">
              <span
                className={`font-display text-[60px] font-semibold leading-[0.85] tracking-[-0.035em] xl:text-[68px] ${
                  extreme ? "hero-num-signal" : "hero-num"
                }`}
              >
                {hasSnow ? snowfall : "…"}
              </span>
              <span className="mb-2 font-mono text-[12px] font-medium uppercase tracking-[0.2em] text-ink-mute">
                cm
              </span>
            </div>
            <div
              className="mt-3 h-[6px] w-full overflow-hidden rounded-full bg-white/10"
              role="img"
              aria-label={hasSnow ? `${snowfall} centimetres of lying snow: ${snowOrigin === "lab" ? "set in Snow Lab" : snowOrigin === "shared" ? "from a shared link, KangriLAB or Snow Lab" : "the real forecast snow"}` : "Snow depth loading"}
            >
              <div
                className="h-full rounded-full"
                style={{
                  width: `${Math.round(t * 100)}%`,
                  background: extreme ? "#f0563a" : (snowfall ?? 0) >= 50 ? "#38bdf8" : "#7dd3fc",
                }}
              />
            </div>
            <div className="mt-1 flex justify-between font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute" aria-hidden="true">
              <span>0</span>
              <span>Read-only here</span>
              <span>100+</span>
            </div>
            <p className="mt-3 rounded-md border border-amber-300/20 border-l-2 border-l-amber-300/70 bg-white/[0.03] px-2.5 py-2 text-[11px] leading-snug text-ink-soft" data-snow-origin>
              <span className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-[#f5c46a]">
                {snowOrigin === "lab"
                  ? "Set in Snow Lab · storm depth"
                  : snowOrigin === "shared"
                    ? "From a shared link · KangriLAB or Snow Lab"
                    : "Real forecast snow · current hour"}
              </span>
              <br />
              {snowOrigin === "lab" ? (
                <>
                  Snow Lab (04) sent this storm&apos;s fresh-snow depth from the full road-network
                  outlook to this map. Send the real forecast snow back, or try another storm, in
                  Snow Lab.
                </>
              ) : snowOrigin === "shared" ? (
                <>
                  This depth came in the link — a storm designed in KangriLAB or Snow Lab, the same
                  model. It is a what-if depth, not the forecast. Change it in Snow Lab (04), or
                  design a different storm in{" "}
                  <a
                    href="https://kangrilab.vercel.app"
                    target="_blank"
                    rel="noreferrer"
                    className="font-medium text-[#c4b5fd] underline decoration-[#c4b5fd]/40 underline-offset-2 hover:text-white"
                  >
                    KangriLAB ↗
                  </a>
                  .
                </>
              ) : (
                <>
                  {hasSnow
                    ? `Current Open-Meteo forecast depth at Gulmarg town (2,650 m)${snowAt ? `, ${snowAt}` : ""} — a forecast (model output), not a gauge reading. `
                    : "Waiting for the current forecast's snow depth. "}
                  Read-only here; change it in Snow Lab (04).
                </>
              )}
            </p>
            <button
              type="button"
              onClick={onOpenLab}
              className="mt-2.5 flex w-full items-center justify-between rounded-md border border-glacier/50 bg-glacier/15 px-2.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-[0.1em] text-[#c9ecff] transition hover:border-glacier hover:bg-glacier hover:text-[#04121e]"
            >
              <span>Change the snow in Snow Lab</span>
              <span aria-hidden="true">→</span>
            </button>
            {extreme && (
              <p className="mt-3 rounded-md border-l-2 border-signal bg-signal-soft/70 px-3 py-2 text-[11px] leading-snug text-signal-dark">
                Extreme depth: every road class is modelled as overwhelmed. Snow on the map stays
                above the forecast snowline only.
              </p>
            )}
            {forecastError && (
              <p className="mt-2 rounded-md border-l-2 border-ochre bg-white/[0.04] px-2.5 py-1.5 text-[10px] leading-snug text-ink-soft">
                {forecastError}
              </p>
            )}
          </section>

          {/* ---------- LAYERS PANEL (opens in the column, never over the map) ---------- */}
          <LayersPanel
            layers={layers}
            onToggle={toggleLayer}
            healthCount={healthHubs.length}
            emergencyCount={emergencyHubs.length}
            exaggeration={exaggeration}
            onExaggeration={setExaggeration}
            surfaceOpacity={surfaceOpacity}
            onSurfaceOpacity={setSurfaceOpacity}
            open={layersOpen}
            onToggleOpen={() => setLayersOpen((v) => !v)}
          />

          <MapLegend snowlineM={snowlineM} snowPossible={snowPossible} result={shownResult} />
        </aside>

        {/* ---------- TELEMETRY ---------- */}
        <aside className="thin-scroll col-bg order-3 flex w-full flex-col gap-3 px-3 pb-6 pt-3 sm:gap-3.5 sm:px-4 sm:pt-4 lg:h-full lg:max-h-full lg:w-[366px] lg:shrink-0 lg:gap-2.5 lg:overflow-y-auto lg:border-l lg:border-white/[0.07] lg:p-3 xl:w-[400px]">
          {metaError && (
            <div className="pointer-events-auto rounded-lg border border-signal bg-paper px-4 py-3 text-[11.5px] leading-snug text-ink shadow-sheet">
              <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.18em] text-signal">
                Mapped hubs unavailable
              </p>
              <p className="mt-1 text-ink-soft">{metaError}</p>
              <button
                type="button"
                onClick={retryMeta}
                className="mt-2 rounded border border-glacier/60 bg-glacier/20 px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-[#c9ecff] transition hover:bg-glacier hover:text-[#04121e]"
              >
                Retry
              </button>
            </div>
          )}

          {error && (
            <div className="pointer-events-auto rounded-lg border border-signal bg-paper px-4 py-3 text-[12px] leading-snug text-ink shadow-sheet">
              <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.18em] text-signal">
                Simulation failed
              </p>
              <p className="mt-1 text-ink-soft">{error}</p>
              <button
                type="button"
                onClick={retry}
                className="mt-2 rounded border border-glacier/60 bg-glacier/20 px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-[#c9ecff] transition hover:bg-glacier hover:text-[#04121e]"
              >
                Retry
              </button>
            </div>
          )}

          {!result && loading && !error && (
            <div className="sheet pointer-events-auto px-4 py-4">
              <p className="kicker">Connecting</p>
              <p className="mt-1.5 text-[12px] leading-snug text-ink-soft">
                Waiting for the simulation service at{" "}
                <span className="font-mono text-ink">{API_URL.replace(/^https?:\/\//, "")}</span>…
              </p>
              <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
                <div className="load-bar" />
              </div>
            </div>
          )}

          {shownResult && (
            <Telemetry
              result={shownResult}
              loading={loading}
              lastUpdated={lastUpdated}
              pinned={pinned}
              onPin={onPin}
              onUnpin={onUnpin}
            />
          )}

          {/* ---------- where the AI is, and is not ---------- */}
          <section className="sheet pointer-events-auto p-3.5" data-ai-role>
            <p className="kicker text-glacier-dark">Where the AI is — and isn&apos;t</p>
            <h2 className="mt-1 font-display text-[17px] font-semibold leading-tight tracking-[-0.01em] text-white">
              The road graph routes you; the surrogate only compares
            </h2>
            <p className="mt-1.5 text-[11.5px] leading-snug text-ink-soft">
              This map runs on the real forecast snow and the road graph — no AI. Snow Lab&apos;s
              valley outlook is the full road-network run too. Forecast (03) is the current Open-Meteo
              forecast (live fetch, or the labelled cached snapshot when the live fetch fails), shown
              as issued.
            </p>
            <details className="group mt-2">
              <summary className="cursor-pointer list-none font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-[#8ea2bd] transition hover:text-white">
                What the two layers do in Snow Lab <span className="text-ink-mute" aria-hidden="true">▸</span>
              </summary>
            <ul className="mt-2 flex flex-col gap-2">
              <li className="flex items-start gap-2">
                <span className="mt-px w-[46px] shrink-0 rounded border border-glacier/50 bg-glacier-soft px-1 py-0.5 text-center font-mono text-[7.5px] font-semibold uppercase leading-none tracking-[0.1em] text-glacier-dark">
                  AI
                </span>
                <span className="text-[11.5px] leading-snug text-ink-soft">
                  <strong className="font-semibold text-ink">Snow Lab (04)</strong> — five storm levers go
                  in; the full road-network run gives fresh snow and the valley-wide outlook, and a
                  gradient-boosting surrogate emulator fitted to those runs is reported beside it as a
                  comparison (and as a labelled fallback if the network run is unavailable). The
                  surrogate is the only AI; a neural network was trained on the same runs, scored lower,
                  and is shown for comparison in Snow Lab. Neither forecasts weather.
                </span>
              </li>
              <li className="flex items-start gap-2">
                <span className="mt-px w-[46px] shrink-0 rounded border border-white/15 px-1 py-0.5 text-center font-mono text-[7.5px] font-semibold uppercase leading-none tracking-[0.1em] text-ink-mute">
                  No AI
                </span>
                <span className="text-[11.5px] leading-snug text-ink-soft">
                  <strong className="font-semibold text-ink">This map (01)</strong> — the real forecast
                  snow sets the depth (change it only in Snow Lab); the road graph works out the
                  response time and route.
                </span>
              </li>
              <li className="flex items-start gap-2">
                <span className="mt-px w-[46px] shrink-0 rounded border border-white/15 px-1 py-0.5 text-center font-mono text-[7.5px] font-semibold uppercase leading-none tracking-[0.1em] text-ink-mute">
                  No AI
                </span>
                <span className="text-[11.5px] leading-snug text-ink-soft">
                  <strong className="font-semibold text-ink">Forecast (03)</strong> — the current
                  Open-Meteo forecast (live fetch, or labelled cached snapshot fallback), shown as issued.
                </span>
              </li>
            </ul>
            </details>
            <button
              type="button"
              onClick={onOpenLab}
              className="mt-2.5 rounded border border-glacier/50 bg-glacier/15 px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-[#c9ecff] transition hover:bg-glacier hover:text-[#04121e]"
            >
              Open Snow Lab →
            </button>
          </section>
        </aside>
      </div>
    </main>
  );
}

/* ====================================================================== */
/*  APP                                                                   */
/* ====================================================================== */

export default function App() {
  const [view, setView] = useState(readView);

  // ---- view navigation (hash keeps deep links and the back button working) --
  useEffect(() => {
    const onHash = () => setView(readView());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const navigate = useCallback((next) => {
    const id = VIEW_IDS.includes(next) ? next : "overview";
    setView(id);
    setMenuOpen(false);
    const hash = id === "overview" ? "" : `#${id}`;
    if (window.location.hash !== hash) {
      window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${hash}`);
    }
    window.scrollTo({ top: 0 });
  }, []);

  // ---- scenario from the URL (shareable links: ?lat=…&lng=…&cm=…) -----------
  const [bootScenario] = useState(() => readScenarioFromUrl());
  const [bootPoint] = useState(() => {
    if (!bootScenario?.point) {
      return { lat: PRESETS[0].lat, lng: PRESETS[0].lng, label: PRESETS[0].name, presetId: PRESETS[0].id };
    }
    return pointForCoords(bootScenario.point.lat, bootScenario.point.lng, "Shared point");
  });

  // ---- backend metadata (hubs, graph, storm lab specs) ----------------------
  const [meta, setMeta] = useState(null);
  const [metaError, setMetaError] = useState(null);
  const [metaSeq, setMetaSeq] = useState(0);
  const [point, setPoint] = useState(bootPoint);
  // Lying snow on the Overview is the real forecast snow for the current hour
  // unless Snow Lab sends a depth over (snowOverride) or a shared link carries one.
  const [snowOverride, setSnowOverride] = useState(bootScenario?.cm ?? null);
  const [snowOrigin, setSnowOrigin] = useState(bootScenario?.cm != null ? "shared" : "forecast");
  const [flySeq, setFlySeq] = useState(0);

  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [retrySeq, setRetrySeq] = useState(0);
  // Point selections and Snow Lab sends run immediately; other snow changes are debounced 300 ms.
  const immediateRef = useRef(true);

  // ---- KangriNAV command layer: palette, shortcuts, pinned scenario, status -----
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [pinned, setPinned] = useState(readPinnedScenario);
  const [toast, setToast] = useState(null);
  const toastTimerRef = useRef(null);
  const [apiStatus, setApiStatus] = useState({ state: "checking", ms: null, at: null });
  const openPalette = useCallback(() => setPaletteOpen(true), []);
  const closePalette = useCallback(() => setPaletteOpen(false), []);
  const closeShortcuts = useCallback(() => setShortcutsOpen(false), []);
  const pushToast = useCallback((text) => {
    if (!text) return;
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    setToast({ id: Date.now(), text });
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      toastTimerRef.current = null;
    }, 2800);
  }, []);
  useEffect(
    () => () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    },
    []
  );

  // Pinned comparison scenario survives reloads.
  useEffect(() => {
    try {
      if (pinned) window.localStorage.setItem(PIN_KEY, JSON.stringify(pinned));
      else window.localStorage.removeItem(PIN_KEY);
    } catch {
      /* private mode / storage disabled: pinning still works for this visit */
    }
  }, [pinned]);

  // Lightweight API liveness probe for the palette footer.
  useEffect(() => {
    let cancelled = false;
    const ping = async () => {
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 6000);
      const t0 = performance.now();
      try {
        const res = await fetch(`${API_URL}/health`, { cache: "no-store", signal: controller.signal });
        const ms = Math.round(performance.now() - t0);
        if (!cancelled) setApiStatus({ state: res.ok ? "ok" : "error", ms, at: Date.now() });
      } catch {
        if (!cancelled) setApiStatus({ state: "error", ms: null, at: Date.now() });
      } finally {
        window.clearTimeout(timer);
      }
    };
    ping();
    const id = window.setInterval(ping, 30000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  // ---- cached forecast + terrain grid (snowline gating & forecast view) -----
  const [forecast, setForecast] = useState(null);
  const [grid, setGrid] = useState(null);
  const [forecastError, setForecastError] = useState(null);
  const [forecastSeq, setForecastSeq] = useState(0);
  const forecastAttemptsRef = useRef(0);

  // The real snow for the current hour: the cached forecast's modelled depth at
  // Gulmarg town (the same number Real situation runs on), not a gauge reading.
  const realSnow = useMemo(() => {
    const cur = forecast?.current;
    if (!forecast?.available || !cur || cur.snow_depth_m == null) return null;
    const cm = Math.round(Math.max(0, Number(cur.snow_depth_m)) * 1000) / 10;
    if (!Number.isFinite(cm)) return null;
    return {
      cm,
      time: cur.time || null,
      provider: forecast.provider || "Open-Meteo",
      stale: Boolean(forecast.is_stale),
    };
  }, [forecast]);
  const snowfall = snowOrigin === "forecast" ? (realSnow ? realSnow.cm : null) : snowOverride;

  // Keep the URL in step with the selected point and depth (no new history entries).
  useEffect(() => {
    if (snowfall == null) return undefined;
    const id = window.setTimeout(() => {
      writeScenarioToUrl({ lat: point.lat, lng: point.lng, cm: snowfall });
    }, 150);
    return () => window.clearTimeout(id);
  }, [point.lat, point.lng, snowfall]);

  // ---- load metadata; keep retrying while the backend wakes up --------------
  const metaAttemptsRef = useRef(0);
  useEffect(() => {
    let cancelled = false;
    let retryTimer = null;
    (async () => {
      try {
        const res = await fetch(`${API_URL}/v1/meta`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (cancelled) return;
        metaAttemptsRef.current = 0;
        setMeta(data);
        setMetaError(null);
      } catch (e) {
        if (cancelled) return;
        // A cold serverless function refuses the first requests; keep trying
        // for about a minute before giving up.
        if (metaAttemptsRef.current < 20) {
          metaAttemptsRef.current += 1;
          setMetaError(
            `Waiting for the backend at ${API_URL} to respond (${e.message || "network error"}). Retrying automatically…`
          );
          retryTimer = window.setTimeout(() => setMetaSeq((s) => s + 1), 3000);
        } else {
          setMetaError(
            `Could not load the mapped hubs from ${API_URL} (${e.message || "network error"}). Check that the backend is running and VITE_API_URL is correct.`
          );
        }
      }
    })();
    return () => {
      cancelled = true;
      if (retryTimer) window.clearTimeout(retryTimer);
    };
  }, [metaSeq]);

  // ---- load the cached forecast and elevation grid --------------------------
  useEffect(() => {
    let cancelled = false;
    let retryTimer = null;
    (async () => {
      try {
        const [fRes, gRes] = await Promise.all([
          fetch(`${API_URL}/v1/forecast`),
          fetch(`${API_URL}/v1/terrain-grid`),
        ]);
        if (!fRes.ok) throw new Error(`forecast HTTP ${fRes.status}`);
        if (!gRes.ok) throw new Error(`terrain grid HTTP ${gRes.status}`);
        const [f, g] = await Promise.all([fRes.json(), gRes.json()]);
        if (cancelled) return;
        forecastAttemptsRef.current = 0;
        setForecast(f);
        setGrid(g);
        setForecastError(null);
      } catch (e) {
        if (cancelled) return;
        if (forecastAttemptsRef.current < 20) {
          forecastAttemptsRef.current += 1;
          setForecastError(
            `Waiting for the forecast snapshot from ${API_URL} (${e.message || "network error"}). Retrying automatically…`
          );
          retryTimer = window.setTimeout(() => setForecastSeq((s) => s + 1), 3000);
        } else {
          setForecastError(
            `Could not load the forecast snapshot from ${API_URL} (${e.message || "network error"}). The snow layer stays hidden until it loads.`
          );
        }
      }
    })();
    return () => {
      cancelled = true;
      if (retryTimer) window.clearTimeout(retryTimer);
    };
  }, [forecastSeq]);

  const retryForecast = useCallback(() => {
    forecastAttemptsRef.current = 0;
    setForecastSeq((s) => s + 1);
  }, []);

  // ---- run the simulation, debounced 300 ms after the last snow change ------
  const netFailuresRef = useRef(0);
  const reqSeqRef = useRef(0);
  useEffect(() => {
    // Wait until the real forecast snow (or a Snow Lab depth) is known.
    if (snowfall == null) return undefined;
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
      };
      try {
        const res = await fetch(`${API_URL}/v1/simulate`, {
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
        // (still starting, or a cold serverless function waking up). Retry
        // automatically for about a minute before showing a manual Retry button.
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
  }, [point, snowfall, retrySeq]);

  const pickPoint = useCallback((lat, lng) => {
    immediateRef.current = true;
    setPoint({
      lat: Number(lat.toFixed(6)),
      lng: Number(lng.toFixed(6)),
      label: "Custom point",
      presetId: null,
    });
  }, []);

  const selectPreset = useCallback((p) => {
    immediateRef.current = true;
    setPoint({ lat: p.lat, lng: p.lng, label: p.name, presetId: p.id });
    setFlySeq((s) => s + 1);
  }, []);

  const retry = useCallback(() => {
    netFailuresRef.current = 0;
    immediateRef.current = true;
    setRetrySeq((s) => s + 1);
  }, []);

  const retryMeta = useCallback(() => {
    metaAttemptsRef.current = 0;
    setMetaSeq((s) => s + 1);
  }, []);

  // Snow Lab -> Overview: the only way the lying snow on the Overview map can
  // change. "lab" sends the storm's fresh-snow depth from the valley outlook;
  // "forecast" sends the real forecast snow for the current hour back.
  const applyFromLab = useCallback(
    (cm, mode = "lab") => {
      if (mode === "forecast") {
        setSnowOrigin("forecast");
        setSnowOverride(null);
      } else {
        const v = Math.max(0, Math.min(100, Math.round(Number(cm) || 0)));
        setSnowOrigin("lab");
        setSnowOverride(v);
      }
      immediateRef.current = true;
      navigate("overview");
    },
    [navigate]
  );

  // ---- command layer: share link, pinned comparison, exports ----------------
  const copyShareLink = useCallback(async () => {
    const url = scenarioUrl({ lat: point.lat, lng: point.lng, cm: snowfall, hash: window.location.hash });
    const ok = await copyText(url);
    pushToast(ok ? "Scenario link copied to clipboard" : "Could not copy — the scenario is already in the address bar");
  }, [point.lat, point.lng, snowfall, pushToast]);

  const pinScenario = useCallback(() => {
    if (!result) {
      pushToast("No simulation result to pin yet");
      return;
    }
    const ci = result.citizen_impact || {};
    const snap = {
      point: { lat: point.lat, lng: point.lng, label: point.label },
      snowfall_cm: Number(result.request?.snowfall_cm ?? snowfall),
      eta_min: Number(result.snow_eta_min),
      baseline_eta_min: Number(result.baseline_eta_min),
      delay_min: result.delay_min != null ? Number(result.delay_min) : null,
      delay_multiplier: result.delay_multiplier != null ? Number(result.delay_multiplier) : null,
      risk: ci.risk_level || null,
      road_status: ci.road_status || null,
      hub: result.nearest_hub?.name || null,
      hub_type: result.nearest_hub?.type || null,
      off_road: Boolean(result.off_road_rescue),
      at: new Date().toISOString(),
    };
    setPinned(snap);
    pushToast(`Pinned ${snap.point.label} at ${snap.snowfall_cm} cm`);
  }, [result, point, snowfall, pushToast]);

  const unpinScenario = useCallback(() => {
    setPinned(null);
    pushToast("Pinned scenario cleared");
  }, [pushToast]);

  const exportScenario = useCallback(
    (kind) => {
      if (!result) {
        pushToast("No simulation result to export yet");
        return;
      }
      const cmVal = Number(result.request?.snowfall_cm ?? snowfall);
      const stamp = `${Math.round(cmVal)}cm-${point.lat.toFixed(4)}_${point.lng.toFixed(4)}`;
      const base = `kangrinav-scenario-${safeFilename(stamp)}`;
      if (kind === "json") {
        const payload = {
          app: "KangriNAV",
          scope: "Gulmarg winter emergency simulator",
          generated_at: new Date().toISOString(),
          note: "Simulation only — a free-flow estimate from mapped roads, not a live dispatch time or operational advice.",
          scenario: {
            point: { label: point.label, lat: point.lat, lng: point.lng },
            snowfall_cm: cmVal,
          },
          pinned: pinned || null,
          result,
        };
        downloadFile(`${base}.json`, JSON.stringify(payload, null, 2), "application/json");
        pushToast("Scenario exported as JSON");
      } else {
        const ci = result.citizen_impact || {};
        const rs = result.route_summary || {};
        const rows = [
          ["field", "value", "unit"],
          ["app", "KangriNAV", ""],
          ["scope", "Gulmarg winter emergency simulator", ""],
          ["generated_at", new Date().toISOString(), "ISO 8601"],
          ["point_label", point.label, ""],
          ["lat", point.lat.toFixed(6), "deg"],
          ["lng", point.lng.toFixed(6), "deg"],
          ["snowfall_cm", cmVal, "cm"],
          ["snow_eta_min", result.snow_eta_min, "min"],
          ["baseline_eta_min", result.baseline_eta_min, "min"],
          ["delay_min", result.delay_min, "min"],
          ["delay_multiplier", result.delay_multiplier, "x"],
          ["risk_level", ci.risk_level || "", ""],
          ["road_status", ci.road_status || "", ""],
          ["road_status_text", ci.road_status_text || "", ""],
          ["nearest_hub", result.nearest_hub?.name || "", ""],
          ["nearest_hub_type", result.nearest_hub?.type || "", ""],
          ["route_distance_km", rs.distance_km ?? "", "km"],
          ["vehicle_km", rs.vehicle_km ?? "", "km"],
          ["walk_closed_km", rs.walk_closed_km ?? "", "km"],
          ["approach_km", rs.approach_km ?? "", "km"],
          ["off_road_rescue", Boolean(result.off_road_rescue), ""],
          [
            "pinned_scenario",
            pinned ? `${pinned.point?.label || "point"} at ${pinned.snowfall_cm} cm, ${pinned.eta_min} min` : "",
            "",
          ],
          ["note", "Simulation only — free-flow estimate from mapped roads; not a live dispatch time.", ""],
        ];
        downloadFile(`${base}.csv`, toCsv(rows), "text/csv");
        pushToast("Scenario exported as CSV");
      }
    },
    [result, point, snowfall, pinned, pushToast]
  );

  // Commands shown in the Ctrl/⌘+K palette.
  const commands = useMemo(() => {
    const out = [];
    for (const v of VIEWS) {
      out.push({
        id: `view-${v.id}`,
        group: "Views",
        label: `Go to ${v.label}`,
        hint: `${v.n} · ${v.id === "overview" ? "landing page" : `#${v.id}`}`,
        keywords: `tab view navigate ${v.label} ${v.n}`,
        run: () => navigate(v.id),
      });
    }
    for (const p of PRESETS) {
      out.push({
        id: `preset-${p.id}`,
        group: "Reference places",
        label: `Pick ${p.name}`,
        hint: p.note,
        keywords: `place preset point ${p.id} ${p.name}`,
        run: () => {
          selectPreset(p);
          navigate("overview");
        },
      });
    }
    out.push(
      {
        id: "act-copy",
        group: "Actions",
        label: "Copy shareable scenario link",
        hint: "Current point, snow depth and tab in the URL",
        keywords: "share url clipboard copy link",
        run: copyShareLink,
      },
      {
        id: "act-pin",
        group: "Actions",
        label: pinned ? "Re-pin current scenario" : "Pin current scenario for comparison",
        hint: pinned
          ? `Pinned: ${pinned.point?.label || "point"} · ${pinned.snowfall_cm} cm · ${Number(pinned.eta_min).toFixed(1)} min`
          : "Snapshot the current result",
        keywords: "pin compare snapshot baseline scenario",
        run: pinScenario,
      }
    );
    if (pinned) {
      out.push({
        id: "act-unpin",
        group: "Actions",
        label: "Clear pinned scenario",
        hint: "Remove the comparison pin",
        keywords: "unpin clear remove compare",
        run: unpinScenario,
      });
    }
    out.push(
      {
        id: "act-json",
        group: "Actions",
        label: "Export scenario as JSON",
        hint: "Full simulation result plus the honesty note",
        keywords: "download export json save file",
        run: () => exportScenario("json"),
      },
      {
        id: "act-csv",
        group: "Actions",
        label: "Export scenario as CSV",
        hint: "One-row summary of the key numbers",
        keywords: "download export csv save file",
        run: () => exportScenario("csv"),
      },
      {
        id: "act-docs",
        group: "Actions",
        label: "Open the API documentation",
        hint: `${API_URL.replace(/^https?:\/\//, "")}/docs`,
        keywords: "api docs swagger fastapi open",
        run: () => window.open(`${API_URL}/docs`, "_blank", "noopener,noreferrer"),
      },
      {
        id: "act-keys",
        group: "Actions",
        label: "Keyboard shortcuts",
        hint: "Press ? anywhere",
        keywords: "help keys keyboard shortcuts",
        run: () => setShortcutsOpen(true),
      }
    );
    return out;
  }, [navigate, selectPreset, copyShareLink, pinScenario, unpinScenario, pinned, exportScenario]);

  // Global keyboard shortcuts: Ctrl/⌘+K, 1–6, [ ], P, ?. Paused while typing.
  useEffect(() => {
    const onKeyDown = (e) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setShortcutsOpen(false);
        setPaletteOpen((o) => !o);
        return;
      }
      if (paletteOpen || shortcutsOpen) return;
      const el = e.target;
      const tag = el?.tagName;
      const typing =
        tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(el?.isContentEditable);
      if (typing || mod || e.altKey) return;
      if (e.key === "?") {
        e.preventDefault();
        setShortcutsOpen(true);
        return;
      }
      if (/^[1-6]$/.test(e.key)) {
        const v = VIEWS[Number(e.key) - 1];
        if (v) {
          e.preventDefault();
          navigate(v.id);
        }
        return;
      }
      if (e.key.toLowerCase() === "p") {
        e.preventDefault();
        pinScenario();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [paletteOpen, shortcutsOpen, view, navigate, pinScenario]);

  const hubs = useMemo(() => (Array.isArray(meta?.hubs) ? meta.hubs : []), [meta]);

  return (
    <div className="relative flex min-h-full w-full flex-col overflow-x-hidden bg-[#070c18] font-sans text-ink lg:h-full lg:flex-row lg:overflow-hidden">
      <TopNav
        view={view}
        onNavigate={navigate}
        onOpenPalette={openPalette}
        mobileOpen={menuOpen}
        onOpenMenu={() => setMenuOpen(true)}
        onCloseMenu={() => setMenuOpen(false)}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        onPin={() => pinScenario()}
        onUnpin={unpinScenario}
        pinned={pinned}
        onCopyLink={copyShareLink}
      />

      <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
      {view === "overview" && (
        <Overview
          point={point}
          snowfall={snowfall}
          snowOrigin={snowOrigin}
          realSnow={realSnow}
          pickPoint={pickPoint}
          selectPreset={selectPreset}
          result={result}
          loading={loading}
          error={error}
          retry={retry}
          lastUpdated={lastUpdated}
          hubs={hubs}
          metaError={metaError}
          retryMeta={retryMeta}
          forecast={forecast}
          forecastError={forecastError}
          grid={grid}
          flySeq={flySeq}
          pinned={pinned}
          onPin={pinScenario}
          onUnpin={unpinScenario}
          onOpenLab={() => navigate("lab")}
        />
      )}

      {view === "situation" && (
        <main className="min-h-0 flex-1">
          <RealSituationView onOpenLab={() => navigate("lab")} grid={grid} />
        </main>
      )}

      {view === "forecast" && (
        <main className="min-h-0 flex-1">
          <ForecastView forecast={forecast} error={forecastError} onRetry={retryForecast} />
        </main>
      )}

      {view === "lab" && (
        <main className="min-h-0 flex-1">
          <SnowLabView
            meta={meta}
            metaError={metaError}
            onRetryMeta={retryMeta}
            point={point}
            onApplyToMap={applyFromLab}
            realSnow={realSnow}
          />
        </main>
      )}

      {view === "datasets" && (
        <main className="min-h-0 flex-1">
          <DataTabView
            meta={meta}
            metaError={metaError}
            onRetryMeta={retryMeta}
            forecast={forecast}
            forecastError={forecastError}
            onRetryForecast={retryForecast}
            grid={grid}
          />
        </main>
      )}

      {view === "data" && (
        <main className="min-h-0 flex-1">
          <DataView meta={meta} metaError={metaError} onRetryMeta={retryMeta} forecast={forecast} />
        </main>
      )}
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={closePalette}
        commands={commands}
        apiStatus={apiStatus}
      />
      <ShortcutsDialog open={shortcutsOpen} onClose={closeShortcuts} />
      <Toast toast={toast} />
    </div>
  );
}
