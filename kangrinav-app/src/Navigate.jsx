import { useEffect, useMemo, useRef } from "react";
import { CircleMarker, MapContainer, Polyline, Rectangle, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";

/**
 * "Where you are" — the citizen map.
 *
 * One map over the mapped valley that answers the only two questions a
 * citizen has: where am I, and what is the way to help from here.
 *
 *  - Tap the map to say where you are (the model snaps the pin to the nearest
 *    mapped road), or press "Use my GPS".
 *  - Every mapped Hospital and Clinic in the OpenStreetMap records is a dot;
 *    tap one to route to it.
 *  - The dotted outline is the study area the model covers.
 *  - The coloured line is the modelled route to the active destination: the
 *    best mapped place for care by default, or the nearest hospital (SOS) or
 *    a named facility. Driven / walked / foot-approach legs keep the same
 *    colours as the Step 4 route card.
 *
 * Positions are unverified OpenStreetMap records and the route is a
 * free-flow simulation at the chosen snow depth — not live road status.
 */

export const SATELLITE_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
export const ROAD_OVERLAY_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}";

/** The mapped study area (same rectangle as KangriLAB's valley maps and the twin). */
export const AREA_BOUNDS = [
  [33.93, 74.22],
  [34.26, 74.54],
];
const HOME_BOUNDS = [
  [33.95, 74.225],
  [34.25, 74.545],
];
const MAX_BOUNDS = [
  [33.86, 74.09],
  [34.36, 74.68],
];

const LEG_COLOR = { vehicle: "#56c4dc", foot: "#cf7be0", approach: "#6bbf9f" };

/** Group consecutive coordinates that share a leg into one polyline. */
export function buildRuns(coords, legs) {
  const runs = [];
  if (!Array.isArray(coords) || coords.length < 2) return runs;
  for (let i = 0; i < coords.length - 1; i++) {
    const leg = legs?.[i] || "approach";
    const a = coords[i];
    const b = coords[i + 1];
    if (!Array.isArray(a) || !Array.isArray(b)) continue;
    const last = runs[runs.length - 1];
    if (last && last.leg === leg) last.positions.push(b);
    else runs.push({ leg, positions: [a, b] });
  }
  return runs;
}

/** Moves the view only when the user asks for a new view (key changes). */
function ViewSync({ view, coords }) {
  const map = useMap();
  const lastKey = useRef(null);
  const lastCoords = useRef(null);
  useEffect(() => {
    if (!view) return;
    try {
      if (view.mode === "route") {
        // Fit the whole route once the route for this destination has arrived
        // (and again if a later result replaces it with a different line).
        if (!Array.isArray(coords) || coords.length < 2) return;
        if (lastKey.current === view.key && lastCoords.current === coords) return;
        map.fitBounds(coords, { padding: [30, 30], maxZoom: 13 });
        lastKey.current = view.key;
        lastCoords.current = coords;
      } else {
        if (lastKey.current === view.key) return;
        if (view.mode === "point" && view.center) map.setView(view.center, view.zoom || 12.5);
        else map.fitBounds(view.bounds || HOME_BOUNDS, { padding: [4, 4] });
        lastKey.current = view.key;
        lastCoords.current = null;
      }
    } catch {
      return; // container still sizing; try on the next render
    }
  }, [view, coords, map]);
  return null;
}

function TapHandler({ onPick }) {
  useMapEvents({
    click(e) {
      if (e?.latlng) onPick(e.latlng);
    },
  });
  return null;
}

/** radius by how many facilities are drawn: a lone pin or a valley of dots. */
function hubRadius(type, zoomed) {
  if (type === "Hospital") return zoomed ? 5.6 : 4.2;
  return zoomed ? 4 : 2.6;
}

export default function NavMap({
  hubs,
  origin,
  route,
  destHub,
  careHub,
  view,
  onPick,
  onHub,
  interactive = true,
}) {
  const runs = useMemo(() => buildRuns(route?.route_coords, route?.route_legs), [route]);
  const centre = origin && Number.isFinite(origin.lat) ? [origin.lat, origin.lng] : [34.05, 74.39];

  // A fitted route means the facilities read at a larger scale; everything
  // else is the valley overview.
  const zoomed = view?.mode === "route";
  const originName = origin?.name || "You are here";

  const keyOf = (h) => h.id || `${h.name}|${h.lat}|${h.lng}`;

  return (
    <MapContainer
      center={centre}
      zoom={11}
      bounds={HOME_BOUNDS}
      minZoom={9}
      maxZoom={16}
      maxBounds={MAX_BOUNDS}
      maxBoundsViscosity={0.5}
      zoomControl={false}
      attributionControl={false}
      scrollWheelZoom={false}
      doubleClickZoom={false}
      className="map-tiles nav-map h-full w-full"
    >
      <TileLayer url={SATELLITE_TILES} maxZoom={16} maxNativeZoom={16} detectRetina={false} />
      <TileLayer url={ROAD_OVERLAY_TILES} maxZoom={16} maxNativeZoom={16} opacity={0.72} detectRetina={false} />
      <Rectangle
        bounds={AREA_BOUNDS}
        pathOptions={{ color: "#9bdcea", weight: 1, opacity: 0.55, dashArray: "4 5", fill: false }}
        interactive={false}
      />
      <ViewSync view={view} coords={runs.length ? route?.route_coords : null} />
      {interactive && <TapHandler onPick={onPick} />}

      {/* every mapped health facility (OpenStreetMap community records, checked against OSM) */}
      {(hubs || []).map((h) => {
        const isDest = destHub && keyOf(destHub) === keyOf(h);
        const isCare = careHub && keyOf(careHub) === keyOf(h);
        // A nursing home is not a hospital (whatever its OSM type says): draw it like a clinic.
        const hospital = h.type === "Hospital" && !h.nursing_home;
        return (
          <CircleMarker
            key={keyOf(h)}
            center={[h.lat, h.lng]}
            radius={isDest ? 7.4 : isCare ? 6.2 : hubRadius(h.type, zoomed)}
            pathOptions={{
              color: isDest ? "#ffffff" : isCare ? "#9bdcea" : "#07111f",
              weight: isDest ? 2.6 : isCare ? 2 : 1,
              fillColor: hospital ? "#9bdcea" : "#bfe6f0",
              fillOpacity: isDest || isCare ? 1 : 0.86,
              bubblingMouseEvents: false,
            }}
            eventHandlers={interactive ? { click: () => onHub && onHub(h) } : undefined}
          >
            <Tooltip direction="top" offset={[0, -6]} className="nav-tip" opacity={1}>
              <strong>{h.name}</strong> · {h.nursing_home ? "Nursing home (not a hospital)" : h.type}
              <br />
              {isDest ? "Destination · " : isCare ? "Best place for care · " : ""}
              tap to route here
            </Tooltip>
          </CircleMarker>
        );
      })}

      {/* the modelled route to the active destination */}
      {runs.map((run, i) => (
        <Polyline
          key={`${route?.hub?.id || "route"}-${i}`}
          positions={run.positions}
          interactive={false}
          pathOptions={{
            color: LEG_COLOR[run.leg] || "#8fd0e6",
            weight: 5,
            opacity: 0.95,
            lineCap: "round",
            lineJoin: "round",
          }}
        />
      ))}

      {/* you */}
      {origin && Number.isFinite(origin.lat) && (
        <CircleMarker
          center={[origin.lat, origin.lng]}
          radius={7.5}
          interactive={false}
          pathOptions={{ color: "#ffffff", weight: 3, fillColor: "#56c4dc", fillOpacity: 1 }}
        />
      )}
      {origin && Number.isFinite(origin.lat) && (
        <CircleMarker
          center={[origin.lat, origin.lng]}
          radius={13}
          interactive={false}
          pathOptions={{ color: "#56c4dc", weight: 1.5, opacity: 0.55, fill: false }}
        />
      )}
      {origin && Number.isFinite(origin.lat) && (
        <CircleMarker
          center={[origin.lat, origin.lng]}
          radius={1}
          interactive={false}
          pathOptions={{ color: "#56c4dc", opacity: 0, fillOpacity: 0 }}
        >
          <Tooltip direction="top" offset={[0, -12]} className="nav-tip nav-tip-you" permanent opacity={1}>
            <strong>{originName}</strong>
          </Tooltip>
        </CircleMarker>
      )}
    </MapContainer>
  );
}
