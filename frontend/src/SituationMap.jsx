import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { MapContainer, TileLayer, ImageOverlay, CircleMarker, Marker, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import SnowLayer from "./SnowLayer.jsx";
import { gridBounds, snowOverlayUrl } from "./snowMask.js";
import { hubColor } from "./ui.js";

/**
 * Map for the Real situation view: the cached forecast's own snow depth,
 * drawn the same way as the Overview map (satellite base, gated snow
 * accumulation above the forecast snowline, clipped falling flakes), with the
 * route from each reference place's nearest mapped responder drawn from that
 * place's forecast-depth simulation. Read-only: the forecast is not a slider.
 */

const CENTRE = [34.0484, 74.3805];
const MAX_BOUNDS = [
  [33.92, 74.21],
  [34.27, 74.55],
];
const SATELLITE_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const ROAD_OVERLAY_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}";

/** Same per-leg route styles as the Overview map. */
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

const ROAD_HEAD_ICON = L.divIcon({
  className: "",
  html: '<div class="road-head"></div>',
  iconSize: [11, 11],
  iconAnchor: [6, 6],
});

const placeIcon = (n, active, dimmed) =>
  L.divIcon({
    className: "",
    html: `<div class="sit-pin${active ? " is-active" : ""}${dimmed ? " is-dimmed" : ""}">${n}</div>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  });

/** Split a place's route_coords into consecutive legs of the same kind. */
function buildLegs(place) {
  const coords = place?.route_coords || [];
  if (coords.length < 2) return [];
  const kinds = Array.isArray(place?.route_legs) ? place.route_legs : [];
  const fallback = place.off_road_rescue || place.eta_mode !== "vehicle" ? "foot" : "vehicle";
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

/** Imperative per-leg polylines (same approach as the Overview's RouteLayer). */
function SituationRoutes({ places, activeId }) {
  const map = useMap();
  const drawn = useMemo(
    () =>
      places.map((p) => ({
        id: p.id,
        active: p.id === activeId,
        legs: buildLegs(p),
      })),
    [places, activeId]
  );

  useEffect(() => {
    if (!map || drawn.length === 0) return undefined;
    // Draw the dimmed routes first so the highlighted one sits on top.
    const ordered = [...drawn].sort((a, b) => Number(a.active) - Number(b.active));
    const lines = [];
    for (const d of ordered) {
      for (const leg of d.legs) {
        const style = LEG_STYLE[leg.kind] || LEG_STYLE.foot;
        const line = L.polyline(leg.positions, {
          pane: "overlayPane",
          ...style,
          opacity: activeId == null || d.active ? 1 : 0.38,
        });
        line.addTo(map);
        lines.push(line);
      }
    }
    return () => {
      for (const line of lines) line.remove();
    };
  }, [map, drawn, activeId]);

  return null;
}

/** Fit all four routes on first load; fly to the chosen place (or back out) after. */
function MapFocus({ places, activeId, focusSeq }) {
  const map = useMap();
  const bounds = useMemo(() => {
    const pts = [];
    for (const p of places) {
      if (Number.isFinite(p.lat) && Number.isFinite(p.lng)) pts.push([p.lat, p.lng]);
      for (const c of p.route_coords || []) pts.push(c);
    }
    return pts.length > 1 ? L.latLngBounds(pts) : null;
  }, [places]);

  useEffect(() => {
    if (!map || !bounds) return;
    if (!focusSeq) {
      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
      return;
    }
    const p = places.find((x) => x.id === activeId);
    if (p) map.flyTo([p.lat, p.lng], Math.max(map.getZoom(), 15), { duration: 0.8 });
    else map.flyToBounds(bounds, { padding: [40, 40], maxZoom: 14, duration: 0.8 });
    // Only when the selection changes, not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, bounds, activeId, focusSeq]);
  return null;
}

function MapZoom({ map }) {
  return (
    <div className="pointer-events-auto absolute right-3 top-3 z-[850] flex flex-col divide-y divide-ink/15 border border-ink/25 bg-paper/95 shadow-sheet backdrop-blur-sm">
      <button
        type="button"
        onClick={() => map?.zoomIn()}
        aria-label="Zoom in"
        className="grid h-9 w-9 place-items-center font-mono text-[15px] leading-none text-ink transition hover:bg-ink hover:text-paper"
      >
        +
      </button>
      <button
        type="button"
        onClick={() => map?.zoomOut()}
        aria-label="Zoom out"
        className="grid h-9 w-9 place-items-center font-mono text-[15px] leading-none text-ink transition hover:bg-ink hover:text-paper"
      >
        −
      </button>
    </div>
  );
}

function MapLegend({ snowlineM, lying }) {
  const snowText =
    snowlineM != null
      ? `Snow drawn only above the ${Math.round(snowlineM).toLocaleString("en-GB")} m forecast snowline · ${Number(lying).toFixed(Number.isInteger(Number(lying)) ? 0 : 1)} cm forecast lying snow`
      : "Snow layer hidden — no snow forecast at any elevation";
  return (
    <div className="pointer-events-none absolute bottom-3 left-3 z-[840] max-w-[264px] border border-ink/20 bg-paper/95 px-2.5 py-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-soft shadow-sheet backdrop-blur-sm sm:max-w-[330px]">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-5 border-t-[3px] border-dashed border-glacier" aria-hidden="true" />
          Drive
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-5 border-t-[3px] border-dotted border-ochre" aria-hidden="true" />
          Walk
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-4 border-t-2 border-dotted border-ochre/70" aria-hidden="true" />
          Approach
        </span>
        <span className="ml-auto hidden text-ink-mute sm:inline">Hub → place</span>
      </div>
      <div className="mt-1.5 flex items-start gap-1.5 border-t border-ink/10 pt-1.5 text-[9px] normal-case tracking-[0.02em]">
        <span
          className="mt-[3px] inline-block h-2 w-2 shrink-0 bg-glacier-soft ring-1 ring-glacier/40"
          aria-hidden="true"
        />
        <span>{snowText}</span>
      </div>
    </div>
  );
}

/** Distinct nearest responders across the places, in order of first use. */
function responders(places) {
  const seen = new Map();
  for (const p of places) {
    const h = p.nearest_hub;
    if (h && h.name && !seen.has(h.name)) seen.set(h.name, h);
  }
  return [...seen.values()];
}

export default function SituationMap({ situation, grid, activeId, focusSeq, onPick }) {
  const [map, setMap] = useState(null);
  const places = useMemo(
    () => (Array.isArray(situation?.places) ? situation.places.filter((p) => !p.error) : []),
    [situation]
  );

  // Same pane setup as the Overview map: snow above the imagery, road names
  // above the snow, routes above both.
  const handleMapRef = useCallback((m) => {
    if (!m) return;
    if (!m.getPane("snowground")) {
      const p = m.createPane("snowground");
      p.style.zIndex = "350";
      p.style.pointerEvents = "none";
    }
    if (!m.getPane("refroads")) {
      const p = m.createPane("refroads");
      p.style.zIndex = "390";
      p.style.pointerEvents = "none";
    }
    setMap(m);
  }, []);

  const lying = Math.max(0, Number(situation?.lying_snow_cm) || 0);
  const t = Math.max(0, Math.min(1, lying / 100));
  const snowlineM = situation?.forecast?.snowline_m ?? null;
  const snowPossible = situation?.forecast?.snow_possible === true;
  const mapFilter = `saturate(${(1.08 - t * 0.46).toFixed(2)}) brightness(${(1.2 - t * 0.21).toFixed(2)}) contrast(${(1.03 - t * 0.06).toFixed(2)})`;
  const groundOpacity = t <= 0 ? 0 : Math.min(0.92, 0.08 + t * 0.72);
  const overlayUrl = useMemo(
    () => (snowPossible ? snowOverlayUrl(grid, snowlineM) : null),
    [grid, snowlineM, snowPossible]
  );
  const hubs = useMemo(() => responders(places), [places]);
  const active = activeId == null ? null : places.find((p) => p.id === activeId) || null;

  return (
    <>
      <div className="h-full w-full transition-[filter] duration-500" style={{ filter: mapFilter }}>
        <MapContainer
          ref={handleMapRef}
          center={CENTRE}
          zoom={13}
          minZoom={11}
          maxZoom={18}
          maxBounds={MAX_BOUNDS}
          maxBoundsViscosity={0.85}
          zoomControl={false}
          attributionControl={false}
          className="map-sat h-full w-full"
        >
          <TileLayer url={SATELLITE_TILES} maxZoom={18} maxNativeZoom={18} detectRetina={false} />
          {overlayUrl && (
            <ImageOverlay
              url={overlayUrl}
              bounds={gridBounds(grid)}
              opacity={groundOpacity}
              pane="snowground"
              interactive={false}
              zIndex={10}
            />
          )}
          <TileLayer
            pane="refroads"
            url={ROAD_OVERLAY_TILES}
            maxZoom={18}
            maxNativeZoom={18}
            opacity={0.92}
            detectRetina={false}
          />
          <SituationRoutes places={places} activeId={activeId} />
          <MapFocus places={places} activeId={activeId} focusSeq={focusSeq} />

          {hubs.map((h) => (
            <CircleMarker
              key={h.name}
              center={[h.lat, h.lng]}
              radius={h.name === active?.nearest_hub?.name ? 6.5 : 5}
              pathOptions={{
                color: "#16191c",
                weight: 1.5,
                fillColor: hubColor(h.type),
                fillOpacity: 0.95,
              }}
            >
              <Tooltip direction="top" offset={[0, -6]} className="hub-tooltip" opacity={1}>
                {h.name} · {h.type} · unverified OSM record
              </Tooltip>
            </CircleMarker>
          ))}

          {active?.road_head && (
            <Marker
              position={[active.road_head.lat, active.road_head.lng]}
              icon={ROAD_HEAD_ICON}
              interactive={false}
              zIndexOffset={550}
            />
          )}

          {places.map((p, i) => {
            const on = p.id === activeId;
            return (
              <Marker
                key={p.id}
                position={[p.lat, p.lng]}
                icon={placeIcon(i + 1, on, activeId != null && !on)}
                zIndexOffset={on ? 900 : 700}
                eventHandlers={{ click: () => onPick?.(p.id) }}
              >
                {/* Mounted only while selected: react-leaflet does not switch a
                    tooltip between hover and permanent after it is created. */}
                {on && (
                  <Tooltip direction="top" offset={[0, -14]} opacity={1} permanent className="hub-tooltip">
                    <span className="font-mono text-[10px]">
                      {i + 1} · {p.name} ·{" "}
                      {p.off_road_rescue ? "off-road foot approach" : `${Number(p.snow_eta_min).toFixed(1)} min`}
                    </span>
                  </Tooltip>
                )}
              </Marker>
            );
          })}
        </MapContainer>
      </div>
      <SnowLayer
        snowfall={lying}
        snowlineM={snowlineM}
        grid={grid}
        snowPossible={snowPossible}
        map={map}
      />
      <MapLegend snowlineM={snowlineM} lying={lying} />
      <MapZoom map={map} />
    </>
  );
}
