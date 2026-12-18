import { useEffect, useMemo } from "react";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";

/** Same keyless Esri base layers the KangriNAV twin uses. */
const SATELLITE_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const ROAD_OVERLAY_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}";

/** One colour per route leg: driven, walked on a shut class, final foot approach. */
const LEG_COLOR = { vehicle: "#38bdf8", foot: "#e879f9", approach: "#34d399" };

function FitRoute({ coords, fitKey }) {
  const map = useMap();
  useEffect(() => {
    if (!Array.isArray(coords) || coords.length === 0 || !Number.isFinite(coords[0][0])) return;
    try {
      if (coords.length === 1) {
        map.setView(coords[0], 15);
      } else {
        map.fitBounds(coords, { padding: [26, 26], maxZoom: 15 });
      }
    } catch {
      /* leaflet can throw while the container is still sizing; the next run fixes it */
    }
    // fitKey identifies one simulation result.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);
  return null;
}

/** Group consecutive coordinates that share a leg into one polyline. */
function buildRuns(coords, legs) {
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

export default function RouteMap({ coords, legs, origin, hub, fitKey }) {
  const runs = useMemo(() => buildRuns(coords, legs), [coords, legs]);
  const start = Array.isArray(coords) && coords.length ? coords[coords.length - 1] : null;
  const center = start || [origin?.lat ?? 34.0484, origin?.lng ?? 74.3805];

  return (
    <div className="relative h-[228px] w-full overflow-hidden rounded-[10px] border border-white/10 bg-[#070c18]" data-route-map>
      <MapContainer
        center={center}
        zoom={14}
        minZoom={10}
        maxZoom={18}
        zoomControl={false}
        attributionControl={false}
        scrollWheelZoom={false}
        className="map-tiles h-full w-full"
      >
        <TileLayer url={SATELLITE_TILES} maxZoom={18} maxNativeZoom={18} detectRetina={false} />
        <TileLayer url={ROAD_OVERLAY_TILES} maxZoom={18} maxNativeZoom={18} opacity={0.8} detectRetina={false} />
        <FitRoute coords={coords} fitKey={fitKey} />
        {runs.map((run, i) => (
          <Polyline
            key={`${fitKey}-${i}`}
            positions={run.positions}
            pathOptions={{
              color: LEG_COLOR[run.leg] || "#8fd0e6",
              weight: 4,
              opacity: 0.95,
              lineCap: "round",
              lineJoin: "round",
            }}
            interactive={false}
          />
        ))}
        {origin && Number.isFinite(origin.lat) && (
          <CircleMarker
            center={[origin.lat, origin.lng]}
            radius={6}
            pathOptions={{ color: "#ffffff", weight: 2, fillColor: "#38bdf8", fillOpacity: 1 }}
          >
            <Tooltip direction="top" offset={[0, -6]}>
              You are here
            </Tooltip>
          </CircleMarker>
        )}
        {hub && Number.isFinite(hub.lat) && (
          <CircleMarker
            center={[hub.lat, hub.lng]}
            radius={7}
            pathOptions={{ color: "#ffffff", weight: 2, fillColor: "#f0563a", fillOpacity: 1 }}
          >
            <Tooltip direction="top" offset={[0, -6]}>
              {hub.name}
            </Tooltip>
          </CircleMarker>
        )}
      </MapContainer>
      <span className="pointer-events-none absolute bottom-1.5 right-1.5 z-[500] rounded bg-black/60 px-1.5 py-0.5 font-mono text-[7.5px] uppercase tracking-[0.08em] text-white/75">
        Imagery © Esri · OSM
      </span>
    </div>
  );
}
