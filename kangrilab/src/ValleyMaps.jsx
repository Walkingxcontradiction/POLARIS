import { useEffect, useMemo, useState } from "react";
import { CircleMarker, ImageOverlay, MapContainer, TileLayer, Tooltip } from "react-leaflet";
import { getJson } from "./api.js";
import { snowlineShift } from "./TwinPanel.jsx";
import { gridBounds, snowOverlayUrl } from "./snowMask.js";

/**
 * Valley maps for KangriLAB: the same full road-network outlook the hero
 * reports, drawn settlement by settlement over the mapped valley. Four views,
 * all reading POST /v1/outlook so they redraw whenever a lever moves:
 *
 *  1. Journey to care - each of the 52 mapped settlements coloured by its
 *     effective minutes to the nearest mapped health facility (Dijkstra over
 *     the drivable graph: drive where a road class is open, walk over snow
 *     where it is shut).
 *  2. Vehicle access - which settlements keep a vehicle route and which are
 *     reached on foot or over snow only, at this storm's snow depth.
 *  3. Snow gate - the 30 m terrain grid at or above the forecast's
 *     snowline (snow is only drawn where the forecast allows it); the storm's
 *     fresh-snow figure scales the shading's opacity.
 *  4. Change vs the forecast as issued - which settlements get slower or lose
 *     vehicle access because of the levers.
 *
 * Nothing here is a weather forecast or a measurement: settlement and facility
 * positions are OpenStreetMap community records (checked against OSM), and the
 * snowline comes from the bundled forecast baseline, not radar or a snow gauge.
 */

const MAP_BOUNDS = [
  [33.955, 74.22],
  [34.27, 74.55],
];
const MAX_BOUNDS = [
  [33.86, 74.09],
  [34.36, 74.68],
];
const SAT_TILES =
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const HEALTH_TYPES = new Set(["Clinic", "Hospital"]);

const fmt = (v, d = 1) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));
const fmt0 = (v) => (v == null || !Number.isFinite(Number(v)) ? "—" : Math.round(Number(v)).toLocaleString("en-GB"));

const TIME_BINS = [
  { max: 15, color: "#6bbf9f", label: "15 min or less" },
  { max: 30, color: "#ecd98a", label: "15–30 min" },
  { max: 60, color: "#e28a3c", label: "30–60 min" },
  { max: Infinity, color: "#ee7d76", label: "over 1 h" },
];

function timeBin(min) {
  const v = Number(min);
  if (!Number.isFinite(v)) return { color: "#64748b", label: "no time" };
  return TIME_BINS.find((b) => v <= b.max) || TIME_BINS[TIME_BINS.length - 1];
}

/** One shared base map: dark-graded satellite imagery over the study area. */
function BaseMap({ children }) {
  return (
    <MapContainer
      bounds={MAP_BOUNDS}
      boundsOptions={{ padding: [4, 4] }}
      zoomSnap={0.25}
      minZoom={9}
      maxZoom={16}
      maxBounds={MAX_BOUNDS}
      maxBoundsViscosity={0.6}
      zoomControl={false}
      attributionControl={false}
      scrollWheelZoom={false}
      doubleClickZoom={false}
      className="h-full w-full"
    >
      <TileLayer url={SAT_TILES} maxZoom={16} maxNativeZoom={16} detectRetina={false} />
      {children}
    </MapContainer>
  );
}

/** Mapped health facilities (OSM community records checked against OSM). Hospitals larger; police posts are not medical. */
function HubDots({ hubs }) {
  if (!hubs || !hubs.length) return null;
  return (
    <>
      {hubs.map((h) => {
        // A nursing home is not a hospital (whatever its OSM type says): draw it like a clinic.
        const hospital = h.type === "Hospital" && !h.nursing_home;
        return (
          <CircleMarker
            key={h.id}
            center={[h.lat, h.lng]}
            radius={hospital ? 4.4 : 2.3}
            pathOptions={{
              color: "#07111f",
              weight: 1,
              fillColor: "#9bdcea",
              fillOpacity: hospital ? 0.98 : 0.72,
            }}
          >
            <Tooltip direction="top" offset={[0, -5]} className="lab-tip" opacity={1}>
              <strong>{h.name}</strong> · {h.nursing_home ? "Nursing home (not a hospital)" : h.type}
              <br />
              {fmt0(h.elevation_m)} m · OSM community record{h.osm_present === false ? " (not found in live OSM check)" : ""}
            </Tooltip>
          </CircleMarker>
        );
      })}
    </>
  );
}

function MapCard({ id, kicker, accent, title, summary, legend, note, children }) {
  return (
    <article
      className="flex flex-col overflow-hidden rounded-md border border-white/10 bg-[#0a1626]/70"
      data-lab-map={id}
    >
      <header className="px-3.5 pb-2.5 pt-3.5">
        <p className={`text-[11px] font-semibold ${accent}`}>{kicker}</p>
        <h3 className="mt-1 font-display text-[17px] font-semibold leading-snug tracking-[-0.01em] text-white">
          {title}
        </h3>
        <p className="mt-1 text-[12.5px] leading-snug text-ink-soft" data-map-summary>
          {summary}
        </p>
      </header>
      <div className="relative h-[320px] w-full overflow-hidden border-y border-white/10 bg-[#07111f]">
        {children}
      </div>
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1.5 px-3.5 pt-2.5" data-map-legend>
        {legend.map((l) => (
          <span
            key={l.label}
            className="inline-flex items-center gap-1.5 text-[11px] text-ink-soft"
          >
            {l.ring ? (
              <span
                className="inline-block h-3 w-3 rounded-full border-2"
                style={{ borderColor: l.color, backgroundColor: l.fill || "transparent" }}
                aria-hidden="true"
              />
            ) : (
              <span
                className="inline-block h-2.5 w-2.5 rounded-md border"
                style={{ backgroundColor: l.color, borderColor: "#07111f" }}
                aria-hidden="true"
              />
            )}
            {l.label}
          </span>
        ))}
      </div>
      {note && <p className="px-3.5 pb-3 pt-1.5 text-[12px] leading-snug text-ink-mute">{note}</p>}
    </article>
  );
}

export default function ValleyMaps({ outlook, baseOutlook, loading }) {
  // Static layers (do not depend on the levers): health facilities, the bundled
  // forecast snowline, and the 30 m terrain grid the snow gate is drawn from.
  const [layers, setLayers] = useState({ hubs: null, forecast: null, grid: null, error: null });
  useEffect(() => {
    let cancelled = false;
    const ctrl = new AbortController();
    (async () => {
      try {
        const [h, f, g] = await Promise.all([
          getJson("/v1/hubs", ctrl.signal),
          getJson("/v1/forecast", ctrl.signal),
          getJson("/v1/terrain-grid", ctrl.signal),
        ]);
        if (cancelled) return;
        setLayers({
          hubs: (h?.hubs || []).filter((x) => HEALTH_TYPES.has(x.type)),
          forecast: f,
          grid: g,
          error: null,
        });
      } catch (e) {
        if (e.name === "AbortError") return;
        if (!cancelled) setLayers((s) => ({ ...s, error: e.message || "Map layers did not load" }));
      }
    })();
    return () => {
      cancelled = true;
      ctrl.abort();
    };
  }, []);

  const places = Array.isArray(outlook?.settlement_places) ? outlook.settlement_places : null;
  const pred = outlook?.prediction || null;
  const basePlaces = Array.isArray(baseOutlook?.settlement_places) ? baseOutlook.settlement_places : null;
  const basePred = baseOutlook?.prediction || null;

  const hubs = layers.hubs;
  const forecast = layers.forecast;
  const grid = layers.grid;
  // The temperature lever moves the snowline at the same rate as on the twin.
  const shiftM = snowlineShift(outlook?.params?.temperature_offset_c);
  const snowlineM = forecast?.available && forecast.snowline_m != null ? Number(forecast.snowline_m) + shiftM : null;
  const snowPossible = forecast?.available ? forecast.snow_possible === true : false;

  const overlay = useMemo(() => {
    if (snowPossible && grid) return snowOverlayUrl(grid, snowlineM);
    return null;
  }, [grid, snowlineM, snowPossible]);

  const baseByName = useMemo(() => {
    const m = new Map();
    for (const p of basePlaces || []) m.set(p.name, p);
    return m;
  }, [basePlaces]);

  if (!places) {
    return (
      <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-lab-maps>
        <p className="kicker">Valley maps · the full road-network run, drawn</p>
        <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
          Four views of what the model predicts
        </h2>
        <p className="mt-3 rounded-md border border-white/10 bg-white/[0.03] px-4 py-5 text-[13px] leading-relaxed text-ink-soft">
          {loading
            ? "Running the full road network across the mapped valley for the maps…"
            : "The valley maps need the road-network outlook, which has not returned yet."}
        </p>
      </section>
    );
  }

  const nSett = Number.isFinite(Number(pred?.n_settlements)) ? Number(pred.n_settlements) : places.length;
  const nFac = Number.isFinite(Number(pred?.n_facilities)) ? Number(pred.n_facilities) : null;
  const nLostShown = pred?.n_losing_access != null ? Math.round(Number(pred.n_losing_access)) : null;
  const nKeep = nLostShown != null ? Math.max(0, nSett - nLostShown) : null;
  const freshCm = pred?.loading_snow_cm != null && Number.isFinite(Number(pred.loading_snow_cm)) ? Number(pred.loading_snow_cm) : null;
  const nAbove = snowlineM != null ? places.filter((p) => Number(p.elevation_m) >= snowlineM).length : null;
  const snowOpacity = freshCm == null ? 0.3 : Math.min(0.82, 0.16 + (Math.min(100, freshCm) / 100) * 0.62);

  // ---- map 4: change against the forecast as issued -------------------------
  const changes = places.map((p) => {
    const b = baseByName.get(p.name);
    const now = Number(p.effective_min);
    const before = b ? Number(b.effective_min) : null;
    const delta = before != null && Number.isFinite(before) && Number.isFinite(now) ? now - before : null;
    const newlyLost = Boolean(b && b.vehicle_reachable && !p.vehicle_reachable);
    return { p, b, before, now, delta, newlyLost };
  });
  const haveBase = changes.some((c) => c.before != null);
  const newlyLostCount = changes.filter((c) => c.newlyLost).length;
  const anyChange = changes.some((c) => c.newlyLost || (c.delta != null && Math.abs(c.delta) >= 0.05));

  const changeColor = (c) => {
    if (c.newlyLost) return "#ee7d76";
    if (c.delta == null) return "#64748b";
    if (c.delta >= 10) return "#e28a3c";
    if (c.delta >= 2) return "#ecd98a";
    return "#6bbf9f";
  };

  const changeSummary = !haveBase
    ? "The forecast-as-issued baseline has not returned yet, so there is nothing to compare against."
    : anyChange
      ? `Median journey ${fmt(basePred?.median_effective_min)} → ${fmt(pred?.median_effective_min)} min · ${newlyLostCount} settlement${
          newlyLostCount === 1 ? "" : "s"
        } lose vehicle access because of the levers.`
      : "Levers are at the forecast as issued: change the storm to see this storm's change here.";

  const snowSummary =
    snowlineM == null
      ? "The forecast baseline's snowline is not available, so no snow shading is drawn."
      : snowPossible
        ? `${shiftM ? "Snowline for this storm" : "Forecast snowline"} ${fmt0(snowlineM)} m · ${nAbove} of ${nSett} mapped settlements sit at or above it · fresh snow ${fmt(freshCm)} cm.`
        : `The bundled forecast baseline puts the snowline at ${fmt0(snowlineM)} m, no snow accumulation is drawn on the terrain.`;

  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-lab-maps>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="kicker">Valley maps · the full road-network run, drawn</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            Four views of what the model predicts
          </h2>
        </div>
        <span className="mt-1 inline-flex items-center gap-1.5 rounded-md border border-ink-line px-2.5 py-1 text-[11px] font-medium text-ink-mute">
          <span
            className={`inline-block h-1.5 w-1.5 rounded-full ${loading ? "animate-pulse bg-ochre" : "bg-moss"}`}
            aria-hidden="true"
          />
          {loading ? "Redrawing from the road network" : "Redrawn with the levers"}
        </span>
      </div>
      <p className="mt-2 max-w-[88ch] text-[13px] leading-relaxed text-ink-soft">
        Every dot is one of the {nSett} mapped settlements and every ring a mapped health facility
        (hospitals larger{nFac ? `; ${nFac} facility nodes in the routing graph` : ""}). All four maps read the same full
        road-network run as the current storm: the bundled forecast baseline moved by the levers, fresh snow at
        the storm&apos;s depth, then Dijkstra over the drivable road graph from every mapped clinic and
        hospital. Drag to pan; hover a dot or ring for its numbers.
      </p>

      <div className="mt-4 grid gap-3.5 md:grid-cols-2">
        {/* ---------------- 1. journey to care ---------------- */}
        <MapCard
          id="care-time"
          kicker="Journey to care"
          accent="text-glacier-dark"
          title="How long each settlement takes to reach care"
          summary={`Median ${fmt(pred?.median_effective_min)} min · slowest tenth ${fmt(pred?.p90_effective_min)} min across ${nSett} mapped settlements.`}
          legend={[
            ...TIME_BINS.map((b) => ({ color: b.color, label: b.label })),
            { ring: true, color: "#ee7d76", label: "no vehicle access (ring)" },
            { color: "#9bdcea", label: "health facility" },
          ]}
          note="Effective time = drive where the road class is open, walk at 3 km/h where it is shut, at this storm's snow depth. Free-flow simulation: no traffic, ploughing or driver behaviour."
        >
          <BaseMap>
            <HubDots hubs={hubs} />
            {places.map((p) => {
              const b = timeBin(p.effective_min);
              return (
                <CircleMarker
                  key={`${p.name}-${p.lat}-${p.lon}`}
                  center={[p.lat, p.lon]}
                  radius={p.vehicle_reachable ? 5.2 : 5.2}
                  pathOptions={{
                    color: p.vehicle_reachable ? "#07111f" : "#ee7d76",
                    weight: p.vehicle_reachable ? 1 : 2.2,
                    fillColor: b.color,
                    fillOpacity: 0.95,
                  }}
                >
                  <Tooltip direction="top" offset={[0, -6]} className="lab-tip" opacity={1}>
                    <strong>{p.name}</strong>
                    <br />
                    {fmt0(p.elevation_m)} m · {fmt(p.effective_min)} min to care
                    <br />
                    {p.vehicle_reachable ? "vehicle route open" : "no vehicle access: on foot or over snow"}
                  </Tooltip>
                </CircleMarker>
              );
            })}
          </BaseMap>
        </MapCard>

        {/* ---------------- 2. vehicle access ---------------- */}
        <MapCard
          id="vehicle-access"
          kicker="Vehicle access"
          accent="text-[#bfe6f0]"
          title="Who a vehicle can still reach"
          summary={
            nLostShown != null
              ? `${nLostShown} of ${nSett} settlements lose vehicle access · ${nKeep} keep a vehicle route.`
              : `Reading vehicle access across ${nSett} mapped settlements.`
          }
          legend={[
            { color: "#6bbf9f", label: "vehicle route open" },
            { color: "#ee7d76", label: "vehicle access lost: foot/snow only" },
            { color: "#9bdcea", label: "health facility" },
          ]}
          note="Access lost means every route to care has to be walked or made over snow; the settlement is still reached, on foot. Closures follow modelled snow-depth thresholds per road class, not road-authority reports."
        >
          <BaseMap>
            <HubDots hubs={hubs} />
            {places.map((p) => (
              <CircleMarker
                key={`${p.name}-${p.lat}-${p.lon}`}
                center={[p.lat, p.lon]}
                radius={5.6}
                pathOptions={{
                  color: "#07111f",
                  weight: 1,
                  fillColor: p.vehicle_reachable ? "#6bbf9f" : "#ee7d76",
                  fillOpacity: 0.95,
                }}
              >
                <Tooltip direction="top" offset={[0, -6]} className="lab-tip" opacity={1}>
                  <strong>{p.name}</strong>
                  <br />
                  {fmt0(p.elevation_m)} m · {fmt(p.effective_min)} min to care
                  <br />
                  {p.vehicle_reachable ? "vehicle route open" : "vehicle access lost: reachable on foot or over snow"}
                </Tooltip>
              </CircleMarker>
            ))}
          </BaseMap>
        </MapCard>

        {/* ---------------- 3. snow gate ---------------- */}
        <MapCard
          id="snow-gate"
          kicker="Snow gate"
          accent="text-[#a9deea]"
          title="Snow is drawn only above the snowline"
          summary={snowSummary}
          legend={[
            { color: "#eef4fa", label: "ground at or above snowline" },
            { color: "#64748b", label: "below the snowline" },
            { color: "#9bdcea", label: "health facility" },
          ]}
          note={`White shading covers the 30 m terrain grid at or above the snowline; its opacity rises with this storm's fresh snow (${fmt(freshCm)} cm). The temperature lever moves the forecast snowline at 6.5 °C per km, which is an estimate. Forecast model output, not radar, not a measurement.`}
        >
          <BaseMap>
            {overlay && (
              <ImageOverlay
                url={overlay.url}
                bounds={gridBounds(grid)}
                opacity={snowOpacity}
                interactive={false}
              />
            )}
            <HubDots hubs={hubs} />
            {places.map((p) => {
              const above = snowlineM != null && Number(p.elevation_m) >= snowlineM;
              return (
                <CircleMarker
                  key={`${p.name}-${p.lat}-${p.lon}`}
                  center={[p.lat, p.lon]}
                  radius={4.2}
                  pathOptions={{
                    color: "#07111f",
                    weight: 1,
                    fillColor: above ? "#ffffff" : "#64748b",
                    fillOpacity: 0.95,
                  }}
                >
                  <Tooltip direction="top" offset={[0, -6]} className="lab-tip" opacity={1}>
                    <strong>{p.name}</strong>
                    <br />
                    {fmt0(p.elevation_m)} m ·{" "}
                    {snowlineM == null ? "snowline n/a" : above ? "at or above the snowline" : "below the snowline"}
                    <br />
                    {fmt(p.effective_min)} min to care
                  </Tooltip>
                </CircleMarker>
              );
            })}
          </BaseMap>
        </MapCard>

        {/* ---------------- 4. change vs the forecast ---------------- */}
        <MapCard
          id="change"
          kicker="Change vs the forecast as issued"
          accent="text-signal-dark"
          title="Where this storm makes care slower"
          summary={changeSummary}
          legend={[
            { color: "#ee7d76", label: "newly loses vehicle access" },
            { color: "#e28a3c", label: "+10 min or more" },
            { color: "#ecd98a", label: "+2 to 10 min" },
            { color: "#6bbf9f", label: "under +2 min" },
            { color: "#9bdcea", label: "health facility" },
          ]}
          note="Change is measured against the same full road-network run on the unmodified forecast: a modelled what-if, not a forecast. Grey dots have no baseline to compare."
        >
          <BaseMap>
            <HubDots hubs={hubs} />
            {changes.map((c) => (
              <CircleMarker
                key={`${c.p.name}-${c.p.lat}-${c.p.lon}`}
                center={[c.p.lat, c.p.lon]}
                radius={c.newlyLost ? 6.4 : 5.2}
                pathOptions={{
                  color: c.newlyLost ? "#ee7d76" : "#07111f",
                  weight: c.newlyLost ? 2 : 1,
                  fillColor: changeColor(c),
                  fillOpacity: 0.95,
                }}
              >
                <Tooltip direction="top" offset={[0, -6]} className="lab-tip" opacity={1}>
                  <strong>{c.p.name}</strong>
                  <br />
                  {c.before != null
                    ? `${fmt(c.before)} → ${fmt(c.now)} min (${
                        c.delta != null && c.delta > 0 ? "+" : ""
                      }${fmt(c.delta)} min)`
                    : `${fmt(c.now)} min to care`}
                  <br />
                  {c.newlyLost
                    ? "newly loses vehicle access"
                    : c.p.vehicle_reachable
                      ? "keeps vehicle access"
                      : "no vehicle access (as issued too)"}
                </Tooltip>
              </CircleMarker>
            ))}
          </BaseMap>
        </MapCard>
      </div>

      {layers.error && (
        <p className="mt-3 border-l-2 border-ochre bg-white/[0.03] px-3 py-2 text-[12px] text-ink-soft">
          Facility rings or the snow gate could not load: {layers.error}
        </p>
      )}
      <p className="mt-3 text-[13px] leading-relaxed text-ink-mute">
        Imagery © Esri, Maxar, Earthstar Geographics · settlement and facility positions: OpenStreetMap
        community records (checked against OSM; presence does not confirm a facility is open or staffed) ·
        times and access are simulation estimates, not live road status or traffic, not a weather observation
      </p>
    </section>
  );
}
