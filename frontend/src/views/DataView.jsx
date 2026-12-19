/** Sources & limits view: what the simulator is built on, and its limits. */

/** Assumed travel speed on foot, over snow or on a shut road (km/h). */
const FOOT_KPH = 3;
/** Pins closer than this to a mapped road need no separate walking approach (m). */
const APPROACH_MIN_M = 40;

const TARGET_LABELS = {
  loading_snow_cm: "Fresh snow, heaviest 24 h (cm)",
  valley_snow_cm: "Snow at the valley floor (cm, period total)",
  valley_rain_mm: "Rain at the valley floor (mm)",
  median_effective_min: "Median journey to care (min)",
  p90_effective_min: "Slowest tenth, journey to care (min)",
  n_over_2h: "Settlements over 2 h from care (count)",
  n_over_4h: "Settlements over 4 h from care (count)",
  n_losing_access: "Settlements losing vehicle access (count)",
};

const CLOSURE = [
  ["Motorway", 45],
  ["National highway (trunk)", 40],
  ["Primary road", 35],
  ["Secondary road", 25],
  ["Tertiary road", 20],
  ["Unclassified / residential", 15],
  ["Service road", 12],
  ["Track / unpaved way", 10],
];

const CHAIN = [
  ["A", "Forecast snowline", "The Open-Meteo forecast's freezing level becomes the snowline. The forecast is fetched live when reachable (the bundled snapshot is the labelled fallback). Ground above the snowline is where snow can fall."],
  ["B", "Terrain mask", "The 30 m Copernicus elevation grid is cut at the snowline, so flakes and accumulation only cover high ground."],
  ["C", "Surrogate emulator (Snow Lab)", "The only AI in KangriNAV. Five levers on the forecast feed a fitted gradient-boosting surrogate - boosted trees, with a lower-scoring neural network (MLP) kept as a comparison candidate in the panel - which emulates the road-network runs in milliseconds. It is reported beside the full road-network valley outlook as a comparison, drives the live model panel and the KangriLAB stress bench, and is shown as a labelled fallback if that run is unavailable. It is not used on the Overview or Real situation maps."],
  ["D", "Road graph", "The lying snow — the real forecast snow by default, or the fresh-snow depth of a storm you send from Snow Lab (from the full road-network outlook, or the labelled surrogate fallback) — sets which road classes close. Dijkstra over the OSM graph returns the route, split into driven, walked and approach legs."],
];

const fmt = (v, d = 1) => {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  return Number(v).toFixed(d);
};

const stampLabel = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  return `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" })} UTC`;
};

function KeyStat({ value, unit, label }) {
  return (
    <div className="border-t border-ink/15 pt-2.5">
      <p className="font-display text-[26px] font-semibold leading-none tracking-[-0.02em] text-ink">
        {value}
        {unit && <span className="ml-1 font-mono text-[9.5px] font-medium uppercase tracking-[0.12em] text-ink-mute">{unit}</span>}
      </p>
      <p className="mt-1.5 font-mono text-[8.5px] uppercase leading-snug tracking-[0.13em] text-ink-mute">{label}</p>
    </div>
  );
}

function Frame({ children }) {
  return (
    <div className="thin-scroll h-full overflow-y-auto bg-[#070c18]">
      <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-3 px-3 py-4 sm:gap-4 sm:px-5 sm:py-6">
        {children}
      </div>
    </div>
  );
}

export default function DataView({ meta, metaError, onRetryMeta, forecast }) {
  if (metaError) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker text-signal">Sources unavailable</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{metaError}</p>
          <button
            type="button"
            onClick={onRetryMeta}
            className="mt-3 border border-ink bg-ink px-3 py-1.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </section>
      </Frame>
    );
  }
  if (!meta) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker">Sources &amp; limits</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Loading the dataset metadata…</p>
          <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </section>
      </Frame>
    );
  }

  const graph = meta.graph || {};
  const terrain = meta.terrain || {};
  const tstats = terrain.stats || {};
  const fl = forecast?.available ? forecast : meta.forecast || {};
  const hubs = Array.isArray(meta.hubs) ? meta.hubs : [];
  const responders = Array.isArray(meta.responders) ? meta.responders : [];
  const osmVer = meta.osm_verification || null;
  const fcLive = forecast?.available ? forecast.source === "live" : null;
  const fcObs = forecast?.available ? forecast.observation || null : null;
  const hubCounts = hubs.reduce((acc, h) => {
    acc[h.type] = (acc[h.type] || 0) + 1;
    return acc;
  }, {});
  const hubSummary = Object.entries(hubCounts)
    .map(([k, v]) => `${v} ${k.toLowerCase()}${v === 1 ? "" : k === "Police" ? "" : "s"}`)
    .join(", ");
  const surro = meta.storm_lab?.surrogate || null;
  const metrics = surro?.metrics || {};
  const warnings = Array.isArray(graph.warnings) ? graph.warnings : [];

  return (
    <Frame>
      {/* ---------------- header ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker text-signal">06 — Sources &amp; limits</p>
        <h2 className="mt-2 font-display text-[32px] font-semibold leading-[1.0] tracking-[-0.02em] text-ink sm:text-[42px]">
          What this is built on
        </h2>
        <p className="mt-3 max-w-[74ch] text-[13px] leading-relaxed text-ink-soft">
          Open map data, a satellite base map, a public elevation model, Open-Meteo weather (fetched
          live when reachable, else the labelled cached snapshot) with a real METAR observation
          cross-check, and one AI — a surrogate fitted to the KangriNAV road-network runs, used in
          Snow Lab only.
          Every piece is listed here with its limits, so a number on the dashboard can be traced to
          where it came from.
        </p>
      </section>

      {/* ---------------- pipeline ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Data flow</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          From forecast to response time
        </h3>
        <div className="mt-4 grid gap-2.5 border-t border-ink/15 pt-4 sm:grid-cols-2 lg:grid-cols-4">
          {CHAIN.map(([letter, title, text]) => (
            <div key={letter} className="flex flex-col border border-ink/15 bg-paper-light/70 px-3 py-3">
              <span className="grid h-6 w-6 place-items-center border border-ink bg-ink font-mono text-[10px] font-semibold text-paper">
                {letter}
              </span>
              <h4 className="mt-2.5 font-display text-[17px] font-semibold leading-tight tracking-[-0.01em] text-ink">
                {title}
              </h4>
              <p className="mt-1.5 text-[11px] leading-relaxed text-ink-soft">{text}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ---------------- sources ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Sources</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          Datasets behind the dashboard
        </h3>
        <div className="thin-scroll mt-4 overflow-x-auto">
          <table className="w-full min-w-[680px] border-collapse text-left align-top">
            <thead>
              <tr className="border-b border-ink/20">
                {["Source", "What it gives the simulator", "Detail"].map((h) => (
                  <th key={h} scope="col" className="py-1.5 pr-5 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="text-[11.5px] leading-relaxed text-ink-soft">
              <tr className="border-b border-ink/10">
                <th scope="row" className="w-[200px] py-3 pr-5 align-top text-[12px] font-semibold text-ink">
                  OpenStreetMap road network
                </th>
                <td className="py-3 pr-5 align-top">Roads, tracks and paths used for routing and road-class closure thresholds.</td>
                <td className="py-3 align-top font-mono text-[10.5px]">
                  {Number(graph.nodes).toLocaleString("en-GB")} nodes · {Number(graph.edges).toLocaleString("en-GB")} edges ·{" "}
                  {fmt(graph.total_length_km, 1)} km of way
                </td>
              </tr>
              <tr className="border-b border-ink/10">
                <th scope="row" className="py-3 pr-5 align-top text-[12px] font-semibold text-ink">
                  Copernicus DEM GLO-30
                </th>
                <td className="py-3 pr-5 align-top">Elevation and slope at every map point; the grid behind the snowline mask. Distributed through Microsoft Planetary Computer.</td>
                <td className="py-3 align-top font-mono text-[10.5px]">
                  30 m posts · {Array.isArray(terrain.shape) ? terrain.shape.join(" × ") : "—"} source grid ·{" "}
                  {fmt(tstats.min_m, 0)}–{fmt(tstats.max_m, 0)} m
                </td>
              </tr>
              <tr className="border-b border-ink/10">
                <th scope="row" className="py-3 pr-5 align-top text-[12px] font-semibold text-ink">
                  Open-Meteo forecast
                </th>
                <td className="py-3 pr-5 align-top">
                  Hourly forecast at Gulmarg town (2,650 m): temperature, snowfall, precipitation, snow depth, freezing level, wind, cloud. Fetched live from Open-Meteo when reachable, else the bundled cached snapshot (labelled). A forecast (model output) — not observed; snow depth is modelled, not measured.{fcObs ? ` Real observation cross-check: ${fcObs.icao || "VISR"} METAR from ${fcObs.station || "Srinagar airport"} (${fcObs.elevation_m ?? 1655} m, regional only, not Gulmarg).` : ""}
                </td>
                <td className="py-3 align-top font-mono text-[10.5px]">
                  {fl.period ? String(fl.period).replace(" to ", " → ") : "—"}
                  <br />
                  {fcLive === true ? "live fetch " : fcLive === false ? "cached fallback " : "retrieved "}
                  {fl.retrieved_at_utc ? stampLabel(fl.retrieved_at_utc) : ""}
                  {fl.fingerprint ? ` · ${fl.fingerprint}` : ""}
                </td>
              </tr>
              <tr className="border-b border-ink/10">
                <th scope="row" className="py-3 pr-5 align-top text-[12px] font-semibold text-ink">
                  Esri World Imagery
                </th>
                <td className="py-3 pr-5 align-top">Satellite base map; Esri World Transportation adds the road names overlay.</td>
                <td className="py-3 align-top font-mono text-[10.5px]">
                  Imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community · Roads © Esri, HERE, Garmin, OSM contributors
                </td>
              </tr>
              <tr className="border-b border-ink/10">
                <th scope="row" className="py-3 pr-5 align-top text-[12px] font-semibold text-ink">
                  OpenStreetMap facilities
                </th>
                <td className="py-3 pr-5 align-top">
                  Mapped hospitals, clinics and police posts that can be assigned as responders. OpenStreetMap community records, checked against live OSM{osmVer?.checked_at_utc ? ` on ${stampLabel(osmVer.checked_at_utc)} (${osmVer.hubs_checked?.present_in_osm} of ${osmVer.hubs_checked?.count} found)` : ""}: a present record means OSM has the feature, not that it is open, staffed or equipped.{responders.length ? ` Also ${responders.length} mapped Ski Patrol / fire-station records (OSM), informational only and not in the routing model.` : ""}
                </td>
                <td className="py-3 align-top font-mono text-[10.5px]">
                  {hubs.length} records{hubSummary ? ` · ${hubSummary}` : ""}
                </td>
              </tr>
              <tr>
                <th scope="row" className="py-3 pr-5 align-top text-[12px] font-semibold text-ink">
                  Surrogate emulator (AI, Snow Lab)
                </th>
                <td className="py-3 pr-5 align-top">
                  The only AI in KangriNAV: a fitted emulator of the road-network runs. It is reported
                  beside the valley outlook as a comparison and drives the live model panel and stress
                  bench; it is shown as a labelled fallback if the road-network run is unavailable.
                  Never used for the map&apos;s point response times.
                </td>
                <td className="py-3 align-top font-mono text-[10.5px]">
                  {surro ? `${surro.family} · ${surro.n_samples} full KangriNAV runs · mean held-out R² ${fmt(surro.mean_heldout_r2, 3)}` : "not loaded"}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* ---------------- road network & off-road rule ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Road network &amp; the off-road rule</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          A pin beside a road is never &ldquo;off-road&rdquo;
        </h3>
        <div className="mt-4 grid gap-6 border-t border-ink/15 pt-4 md:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">
          <div className="flex flex-col gap-3 text-[12px] leading-relaxed text-ink-soft">
            <p>
              The drivable network is {Number(graph.drivable_nodes).toLocaleString("en-GB")} nodes and{" "}
              {Number(graph.drivable_edges).toLocaleString("en-GB")} edges of the {Number(graph.nodes).toLocaleString("en-GB")}-node
              OpenStreetMap graph. Track edges at or above {fmt(graph.high_track_elevation_m, 0)} m mean
              elevation are excluded from it as snow-season non-drivable (high summer tracks).
            </p>
            <p>
              <strong className="font-semibold text-ink">Off-road is measured to the road, not to the junction.</strong>{" "}
              A pin is treated as off-road only when it lies more than{" "}
              {Number(graph.drivable_snap_limit_m).toLocaleString("en-GB")} m from the nearest drivable road{" "}
              <em>segment</em>. Because the distance is to the line itself, a pin on the roadside is
              never flagged off-road however far away its nearest mapped junction is.
            </p>
            <p>
              <strong className="font-semibold text-ink">The last metres are walked, and timed.</strong>{" "}
              When a pin is more than {APPROACH_MIN_M} m from the mapped road — driveways, forecourts and
              building entrances are not mapped in OpenStreetMap here — that hop is a separate{" "}
              <span className="font-medium text-ink">approach</span> leg, walked at {FOOT_KPH} km/h and
              added to both the clear and snowy times. The route up to the road is still driven (or
              walked only where its road class is shut at the snow depth).
            </p>
            <p>
              <strong className="font-semibold text-ink">Each leg is drawn as what it is.</strong> A route
              is split into per-leg labels: solid-dashed glacier for driven stretches, dotted ochre
              where a shut road class or a trail is walked, and a lighter dotted approach from the
              road to the pin. The map only turns ochre when the model is actually asking someone to
              walk.
            </p>
            <p>
              An off-road pin (more than {Number(graph.drivable_snap_limit_m).toLocaleString("en-GB")} m from any
              drivable road) gets a foot approach from the nearest road head over mapped tracks, again
              at {FOOT_KPH} km/h, with the road-head marker on the map and a stated caveat that ski
              runs, boot-packs and lifts are not in the graph.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-4 md:pl-5">
            <KeyStat value={Number(graph.drivable_nodes).toLocaleString("en-GB")} label="Drivable graph nodes" />
            <KeyStat value={Number(graph.drivable_edges).toLocaleString("en-GB")} label="Drivable road edges" />
            <KeyStat value={fmt(graph.total_length_km, 0)} unit="km" label="Total mapped road length" />
            <KeyStat value={fmt(graph.high_track_elevation_m, 0)} unit="m" label="High tracks excluded above this" />
            <KeyStat value={fmt(graph.drivable_snap_limit_m, 0)} unit="m" label="Off-road limit from nearest road" />
            <KeyStat value={String(APPROACH_MIN_M)} unit="m" label="Walked approach beyond this gap" />
          </div>
        </div>
        {warnings.length > 0 && (
          <div className="mt-4 border-t border-ink/15 pt-3">
            <p className="kicker text-[8.5px]">Graph caveats reported by the builder</p>
            <ul className="mt-1.5 space-y-1.5">
              {warnings.map((w, i) => (
                <li key={i} className="flex gap-2 text-[11px] leading-snug text-ink-soft">
                  <span className="mt-[6px] h-[5px] w-[5px] shrink-0 bg-ochre" aria-hidden="true" />
                  <span>{w}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* ---------------- assumptions ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Model assumptions</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          Thresholds and speeds are planning assumptions
        </h3>
        <div className="mt-4 grid gap-6 border-t border-ink/15 pt-4 md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
          <div>
            <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">
              Road class closes at lying snow of
            </p>
            <table className="mt-2 w-full border-collapse text-left">
              <tbody>
                {CLOSURE.map(([label, cm]) => (
                  <tr key={label} className="border-b border-ink/10 last:border-b-0">
                    <th scope="row" className="py-1.5 text-[11.5px] font-normal text-ink-soft">{label}</th>
                    <td className="py-1.5 text-right font-mono text-[11px] text-ink">{cm} cm</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-[10.5px] leading-relaxed text-ink-mute">
              Higher classes are assumed cleared first, so they tolerate more snow. A road shut at the
              chosen depth is not removed from the route: it is walked at {FOOT_KPH} km/h (KangriNAV&apos;s
              over-snow speed).
            </p>
          </div>
          <div className="flex flex-col gap-3 text-[12px] leading-relaxed text-ink-soft">
            <p>
              <strong className="font-semibold text-ink">Speeds.</strong> Free-flow mountain-road speeds by
              class (tertiary 28, secondary 35, primary 40, trunk 50, unclassified 20, residential 18,
              track 10, service 15 km/h) multiplied by a winter factor: clear 1.00, wet 0.85, light snow
              0.65, heavy snow 0.40, ice 0.30, closed 0. No traffic, turn restrictions, ploughing
              progress or driver behaviour is modelled.
            </p>
            <p>
              <strong className="font-semibold text-ink">Snow chains (hypothetical lever).</strong> &ldquo;4×4 with
              snow chains&rdquo; raises the closure depth by 50 % and gives a 0.45× speed factor on low-class
              roads only (tertiary, unclassified, residential, track, service). Higher classes are
              unchanged. It is an illustrative lever, not a validated intervention.
            </p>
            <p>
              <strong className="font-semibold text-ink">Risk bands.</strong> Aligned with KangriNAV&apos;s TTES bands
              (15, 30, 60, 120, 240 min): low up to 30 min by vehicle; moderate 30–60 min; high above
              60 min or whenever any part is on foot; critical above 120 min or at 100 cm or more of
              lying snow, where every road class is treated as overwhelmed.
            </p>
            <p>
              <strong className="font-semibold text-ink">Responder choice.</strong> The assigned unit is the
              mapped facility with the shortest modelled travel time under the scenario. A police post
              can therefore be the fastest responder; that is stated on the card because it is not a
              medical facility.
            </p>
          </div>
        </div>
      </section>

      {/* ---------------- surrogate accuracy ---------------- */}
      {surro && (
        <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
          <p className="kicker">AI surrogate accuracy</p>
          <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
            Held-out scores for every target
          </h3>
          <p className="mt-2 max-w-[72ch] text-[12px] leading-relaxed text-ink-soft">
            {surro.family} surrogate emulator, {surro.n_samples} runs, mean held-out R²{" "}
            {fmt(surro.mean_heldout_r2, 3)}. These scores compare the emulator with the full road-network
            run on runs it did not train on (the valley outlook itself is the road-network run, not
            this emulator); MAE is in the target&apos;s own units. The full comparison against
            constant, ridge and neural-network baselines, with error intervals, is served by{" "}
            <code className="font-mono text-[10.5px]">/v1/validation</code> and shown in KangriLAB.
          </p>
          <div className="thin-scroll mt-4 overflow-x-auto">
            <table className="w-full min-w-[520px] border-collapse text-left">
              <thead>
                <tr className="border-b border-ink/20">
                  {["Target", "Held-out R²", "MAE", "Note"].map((h) => (
                    <th key={h} scope="col" className="py-1.5 pr-5 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-ink-mute">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.keys(TARGET_LABELS).filter((k) => k !== "n_over_4h").map((k) => {
                  const m = metrics[k];
                  return (
                    <tr key={k} className="border-b border-ink/10 last:border-b-0">
                      <th scope="row" className="py-2 pr-5 text-[11.5px] font-normal text-ink">{TARGET_LABELS[k]}</th>
                      <td className="py-2 pr-5 font-mono text-[11px] text-ink-soft">{m ? fmt(m.r2, 3) : "—"}</td>
                      <td className="py-2 pr-5 font-mono text-[11px] text-ink-soft">{m ? fmt(m.mae, 2) : "—"}</td>
                      <td className="py-2 text-[11px] text-ink-mute">
                        {k.startsWith("n_") ? "Count of 52 mapped settlements — clipped to observed range" : "Clipped to observed range"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* ---------------- limits & disclaimer ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Limits &amp; disclaimer</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          What this simulator cannot tell you
        </h3>
        <ul className="mt-4 grid gap-x-8 gap-y-2 border-t border-ink/15 pt-4 sm:grid-cols-2">
          {[
            "Travel times are free-flow model estimates, not guaranteed response times or live dispatch.",
            "Road closures follow assumed snow-depth thresholds, not orders or conditions reported by any road authority.",
            "The forecast is an external product (Open-Meteo), fetched live when reachable and otherwise a labelled cached snapshot. Either way it is a forecast (model output), not an observation, and snow depth is modelled, not measured at Gulmarg. The METAR cross-check is from Srinagar airport in the valley, not Gulmarg.",
            "Facilities are OpenStreetMap community records checked against live OSM; presence does not confirm a facility is open, staffed or equipped, and similarly named places can be duplicated. Mapped Ski Patrol and fire-station records are informational and not in the routing model.",
            "No live road-closure or traffic feed is connected: closure classes follow KangriNAV's own thresholds, and ETAs assume free-flow speeds. Check the official J&K Traffic Police advisories (trafficpolice.jk.gov.in/advisory.html) before travelling.",
            "Ski runs, ropeways, informal tracks and helicopter access are not in the routing graph; the off-road approach is a foot party on mapped tracks only.",
            "Avalanche hazard, slope stability, bridge condition and building safety are not assessed.",
            "The valley outlook is the full road-network model. The AI surrogate is a regression fit to those runs on the bundled forecast baseline (the snapshot the surrogate was fitted to, not the live weather): it is shown beside the outlook as a comparison, drives the model panel and stress bench, and is labelled as a fallback if the road-network run is unavailable. A neural network was trained on the same runs, scored lower, and is kept as a comparison candidate. Neither layer forecasts weather; both reproduce model runs.",
          ].map((t, i) => (
            <li key={i} className="flex gap-2 text-[11.5px] leading-relaxed text-ink-soft">
              <span className="mt-[6px] h-[5px] w-[5px] shrink-0 bg-signal" aria-hidden="true" />
              <span>{t}</span>
            </li>
          ))}
        </ul>
        <p className="mt-4 border-t border-ink/15 pt-3 text-[11.5px] leading-relaxed text-ink-soft">
          {meta.disclaimer}
        </p>
        <div className="mt-3 flex flex-col gap-1 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-mute/85">
          <span>Map imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community</span>
          <span>Road overlay © Esri, HERE, Garmin, © OpenStreetMap contributors</span>
          <span>Map data © OpenStreetMap contributors · Open Database License (ODbL)</span>
          <span>
            Elevation: Copernicus DEM GLO-30 via Microsoft Planetary Computer
            {terrain.tiles?.length ? ` · tiles ${terrain.tiles.join(", ")}` : ""}
          </span>
          {meta.generated_at_utc && <span>Artifacts generated {stampLabel(meta.generated_at_utc)}</span>}
        </div>
      </section>
    </Frame>
  );
}
