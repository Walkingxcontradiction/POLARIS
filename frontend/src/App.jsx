import { useCallback, useEffect, useRef, useState } from "react";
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
import SnowLayer from "./SnowLayer.jsx";
import Telemetry from "./Telemetry.jsx";
import { hubColor, snowWord } from "./ui.js";

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:7860").replace(/\/+$/, "");

/** Map opens centred on Gulmarg town. */
const MAP_CENTRE = [34.0484, 74.3805];
/** Slightly inside the area the backend accepts, so clicks do not fall outside it. */
const MAX_BOUNDS = [
  [33.92, 74.21],
  [34.27, 74.55],
];

/** One plain street-map base. No imagery, no layer switcher; tinted dark in CSS. */
const BASE_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";

const PRESETS = [
  { id: "market", name: "Gulmarg Market", lat: 34.04897, lng: 74.39212, note: "Town centre · ~2,650 m" },
  { id: "gondola", name: "Gondola Phase 1", lat: 34.04564, lng: 74.38463, note: "G1 base station" },
  { id: "tangmarg", name: "Tangmarg Road Hairpins", lat: 34.053, lng: 74.4139, note: "Gulmarg–Tangmarg road" },
  { id: "apharwat", name: "Apharwat Ridge", lat: 34.02044, lng: 74.33699, note: "~4,140 m · off the drivable network" },
];

const QUICK_DEPTHS = [0, 10, 25, 50, 100];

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
    <div className="pointer-events-auto absolute right-3 top-3 z-[850] flex flex-col divide-y divide-ink/15 border border-ink/25 bg-paper/95 shadow-sheet backdrop-blur-sm lg:bottom-4 lg:left-1/2 lg:right-auto lg:top-auto lg:-translate-x-1/2 lg:flex-row lg:divide-x lg:divide-y-0">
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
      <button
        type="button"
        onClick={() => map?.flyTo([point.lat, point.lng], Math.max(map.getZoom(), 14), { duration: 0.8 })}
        aria-label="Centre on the selected point"
        className="grid h-9 w-9 place-items-center font-mono text-[8px] font-semibold uppercase tracking-[0.08em] text-ink transition hover:bg-ink hover:text-paper"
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
              color: "#0e1113",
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
        color: "#e6b34a",
        weight: 5,
        dashArray: "1 9",
        lineCap: "round",
        lineJoin: "round",
      }
    : {
        color: "#8fd0e6",
        weight: 5,
        dashArray: "10 7",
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

export default function App() {
  const [metaError, setMetaError] = useState(null);
  const [metaSeq, setMetaSeq] = useState(0);
  const [hubs, setHubs] = useState([]);
  const [map, setMap] = useState(null);

  const [point, setPoint] = useState({
    lat: PRESETS[0].lat,
    lng: PRESETS[0].lng,
    label: PRESETS[0].name,
    presetId: PRESETS[0].id,
  });
  const [snowfall, setSnowfall] = useState(25);
  const [flySeq, setFlySeq] = useState(0);

  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [retrySeq, setRetrySeq] = useState(0);
  // Point selections run immediately; slider changes are debounced 300 ms.
  const immediateRef = useRef(true);

  // ---- load the mapped hubs; keep retrying while the backend wakes up ------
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
        setHubs(Array.isArray(data.hubs) ? data.hubs : []);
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

  // ---- run the simulation, debounced 300 ms after the last slider change --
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
      };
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

  const shownResult = error ? null : result;
  const assignedHub = shownResult?.nearest_hub || null;

  // ---- snow-on-map visuals --------------------------------------------------
  const t = Math.max(0, Math.min(1, snowfall / 100));
  const extreme = snowfall >= 100;
  const mapFilter = `saturate(${(0.7 - t * 0.38).toFixed(2)}) brightness(${(1 + t * 0.03).toFixed(2)}) contrast(${(1 - t * 0.07).toFixed(2)}) sepia(${(0.1 + t * 0.12).toFixed(2)}) hue-rotate(${Math.round(172 + t * 16)}deg)`;

  return (
    <div className="relative min-h-full w-full overflow-x-hidden bg-[#0e1113] font-sans text-ink lg:h-full lg:overflow-hidden">
      {/* ============================== MAP ============================== */}
      <div className="relative z-0 h-[48svh] min-h-[320px] w-full overflow-hidden bg-[#0e1216] lg:absolute lg:inset-0 lg:h-full lg:min-h-0">
        <div className="h-full w-full transition-[filter] duration-500" style={{ filter: mapFilter }}>
          <MapContainer
            ref={setMap}
            center={MAP_CENTRE}
            zoom={14}
            minZoom={11}
            maxZoom={18}
            maxBounds={MAX_BOUNDS}
            maxBoundsViscosity={0.85}
            zoomControl={false}
            attributionControl={false}
            className="map-tinted h-full w-full"
          >
            <TileLayer url={BASE_TILES} maxZoom={19} detectRetina={false} />
            <ClickCatcher onPick={pickPoint} />
            <MapFly target={point} seq={flySeq} />
            <HubLayer hubs={hubs} assigned={assignedHub} onSimulate={pickPoint} />
            <RouteLayer result={shownResult} />
            <Marker position={[point.lat, point.lng]} icon={PIN_ICON} zIndexOffset={800}>
              <Tooltip direction="top" offset={[0, -12]} opacity={1} permanent className="coord-tooltip">
                <span className="font-mono text-[10px]">
                  {point.lat.toFixed(4)}, {point.lng.toFixed(4)}
                </span>
              </Tooltip>
            </Marker>
          </MapContainer>
        </div>
        <SnowLayer snowfall={snowfall} />
        <MapControls map={map} point={point} />
      </div>

      {/* ============================== COLUMNS ============================== */}
      <div className="relative z-[1000] mx-auto flex w-full max-w-[1700px] flex-col gap-3 p-3 sm:gap-3.5 sm:p-4 lg:pointer-events-none lg:absolute lg:inset-0 lg:max-w-none lg:flex-row lg:items-start lg:justify-between lg:gap-5 lg:p-4">
        {/* ---------- LEFT · CONTROLS ---------- */}
        <aside className="thin-scroll pointer-events-auto flex w-full flex-col gap-3 sm:gap-3.5 lg:max-h-[calc(100vh-32px)] lg:w-[328px] lg:shrink-0 lg:overflow-y-auto lg:pb-1 lg:pr-1">
          <header className="sheet px-4 py-4 sm:px-5 sm:py-5">
            <p className="font-mono text-[8.5px] font-medium uppercase tracking-[0.2em] text-signal">
              Gulmarg · Baramulla · Jammu &amp; Kashmir
            </p>
            <h1 className="mt-2.5 font-display text-[31px] font-semibold leading-[0.98] tracking-[-0.02em] text-ink sm:text-[35px]">
              Snow &amp; the road to care
            </h1>
            <p className="mt-2.5 max-w-[32ch] text-[12.5px] leading-relaxed text-ink-soft">
              Pick a point. Set how much snow is lying. See what it does to the time help takes.
            </p>
            <div className="mt-3.5 flex items-center justify-between gap-2 border-t border-ink/15 pt-2.5 font-mono text-[8px] font-medium uppercase tracking-[0.16em] text-ink-mute">
              <span className="flex items-center gap-1.5">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-moss" aria-hidden="true" />
                Winter emergency simulator
              </span>
              <span className="text-signal">Simulation only</span>
            </div>
          </header>

          <section className="sheet p-4 sm:p-5">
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
                    className={`flex min-h-[58px] flex-col justify-between border px-2.5 py-2 text-left transition ${
                      active
                        ? "border-ink bg-ink text-paper"
                        : "border-ink/20 bg-paper-light/60 text-ink hover:border-ink/60 hover:bg-paper-light"
                    }`}
                  >
                    <span className="text-[11.5px] font-semibold leading-tight">{p.name}</span>
                    <span
                      className={`mt-1 text-[9px] leading-tight ${
                        active ? "text-paper/65" : "text-ink-mute"
                      }`}
                    >
                      {p.note}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          <section className="sheet p-4 sm:p-5">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="kicker text-ink-soft">02 — How much snow</h2>
              <span
                className={`font-mono text-[9px] font-medium uppercase tracking-[0.16em] ${
                  extreme ? "text-signal" : "text-ink-mute"
                }`}
              >
                {snowWord(snowfall)}
              </span>
            </div>
            <div className="mt-1 flex items-end gap-2">
              <span
                className={`font-display text-[64px] font-semibold leading-[0.85] tracking-[-0.035em] ${
                  extreme ? "text-signal" : "text-ink"
                }`}
              >
                {snowfall}
              </span>
              <span className="mb-2 font-mono text-[12px] font-medium uppercase tracking-[0.2em] text-ink-mute">
                cm
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              step={1}
              value={snowfall}
              onChange={(e) => setSnowfall(Number(e.target.value))}
              className="depth-slider mt-3"
              style={{
                "--pct": `${t * 100}%`,
                "--fill": extreme ? "#cf432b" : snowfall >= 50 ? "#1f6a85" : "#16191c",
              }}
              aria-label="Lying snow depth in centimetres (0 to 100)"
              aria-valuetext={`${snowfall} centimetres`}
            />
            <div className="mt-0.5 flex justify-between font-mono text-[9px] text-ink-mute" aria-hidden="true">
              {[0, 25, 50, 75, 100].map((v) => (
                <span key={v} className={snowfall >= v ? "text-ink-soft" : ""}>
                  {v}
                </span>
              ))}
            </div>
            <div className="mt-3 grid grid-cols-4 gap-1.5">
              {QUICK_DEPTHS.filter((v) => v < 100).map((v) => {
                const on = snowfall === v;
                return (
                  <button
                    key={v}
                    type="button"
                    onClick={() => setSnowfall(v)}
                    className={`border px-2 py-1 font-mono text-[10px] font-medium uppercase tracking-[0.06em] transition ${
                      on
                        ? "border-ink bg-ink text-paper"
                        : "border-ink/25 text-ink-soft hover:border-ink/60 hover:text-ink"
                    }`}
                  >
                    {v} cm
                  </button>
                );
              })}
            </div>
            <button
              type="button"
              onClick={() => setSnowfall(100)}
              className={`mt-1.5 flex w-full items-center justify-between border px-2.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-[0.1em] transition ${
                extreme
                  ? "border-signal bg-signal text-paper"
                  : "border-ink/30 border-dashed text-ink-soft hover:border-signal hover:text-signal"
              }`}
            >
              <span>100 cm · whiteout</span>
              <span aria-hidden="true">→</span>
            </button>
            {extreme ? (
              <p className="mt-3 border-l-2 border-signal bg-signal-soft/70 px-3 py-2 text-[11px] leading-snug text-signal-dark">
                Extreme depth: the blizzard and whiteout are now on the map, and the model treats
                every road class as overwhelmed.
              </p>
            ) : (
              <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">
                Lying snow on the ground — the number the road-closure and response model reacts to.
                Drag to 100 cm to see the whiteout.
              </p>
            )}
          </section>
        </aside>

        {/* ---------- RIGHT · TELEMETRY ---------- */}
        <aside className="thin-scroll pointer-events-auto flex w-full flex-col gap-3 sm:gap-3.5 lg:max-h-[calc(100vh-32px)] lg:w-[398px] lg:shrink-0 lg:overflow-y-auto lg:pb-1 lg:pl-1">
          {metaError && (
            <div className="pointer-events-auto border border-signal bg-paper px-4 py-3 text-[11.5px] leading-snug text-ink shadow-sheet">
              <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.18em] text-signal">
                Mapped hubs unavailable
              </p>
              <p className="mt-1 text-ink-soft">{metaError}</p>
              <button
                type="button"
                onClick={retryMeta}
                className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
              >
                Retry
              </button>
            </div>
          )}

          {error && (
            <div className="pointer-events-auto border border-signal bg-paper px-4 py-3 text-[12px] leading-snug text-ink shadow-sheet">
              <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.18em] text-signal">
                Simulation failed
              </p>
              <p className="mt-1 text-ink-soft">{error}</p>
              <button
                type="button"
                onClick={retry}
                className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
              >
                Retry
              </button>
            </div>
          )}

          {!result && loading && !error && (
            <div className="sheet pointer-events-auto px-4 py-4 sm:px-5">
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
            <Telemetry result={shownResult} loading={loading} lastUpdated={lastUpdated} />
          )}
        </aside>
      </div>
    </div>
  );
}
