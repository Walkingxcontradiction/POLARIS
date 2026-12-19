/**
 * Where the numbers on screen come from, always visible under the command bar.
 * Every label is read from the backend's own data_status block: nothing here
 * is asserted by the interface.
 */
const TONE = {
  LIVE: "text-glacier",
  RECENT: "text-glacier",
  CACHED: "text-ochre",
  STALE: "text-ochre",
  UNAVAILABLE: "text-ochre",
};
const word = (s) => (s ? s.charAt(0) + s.slice(1).toLowerCase() : "Checking");

function clock(iso) {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return null;
  return `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}, ${d.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC",
  })} UTC`;
}

function Source({ name, status, tone = "text-ink", detail, title }) {
  return (
    <div className="flex shrink-0 items-baseline gap-2 whitespace-nowrap" title={title}>
      <dt className="text-ink-mute">{name}</dt>
      <dd>
        <span className={`font-semibold ${tone}`}>{status}</span>
        {detail && <span className="ml-2 text-ink-soft">{detail}</span>}
      </dd>
    </div>
  );
}

export default function StatusStrip({ forecast, hubCount }) {
  const fs = forecast?.data_status?.forecast;
  const ob = forecast?.data_status?.observation;
  const obs = forecast?.observation;
  const state = fs?.status || null;
  const when = clock(fs?.retrieved_at_utc || forecast?.retrieved_at_utc);
  return (
    <div className="flex shrink-0 items-center gap-5 overflow-x-auto border-b border-ink-line bg-[#07111f] pl-4 lg:pr-4 text-[12.5px] [scrollbar-width:none]" data-source-strip>
      <dl className="flex h-9 items-center gap-5">
        <Source
          name="Open-Meteo forecast"
          status={word(state)}
          tone={TONE[state] || "text-ink"}
          detail={when}
          title={(fs?.reasons || []).join(" ")}
        />
        <Source
          name="Observation"
          status={word(ob?.status)}
          tone={TONE[ob?.status] || "text-ink"}
          detail={obs?.temperature_c != null ? `Srinagar ${obs.temperature_c} °C` : null}
          title="Srinagar airport is on the valley floor. It is not a Gulmarg measurement."
        />
        <Source name="Snow depth" status="Modelled" />
        <Source
          name="Facilities"
          status={hubCount ? `${hubCount} from OSM, unverified` : "Loading"}
          title="OpenStreetMap community records. A record does not confirm that a facility is open or staffed."
        />
      </dl>
      <p className="sticky right-0 ml-auto flex h-9 shrink-0 items-center whitespace-nowrap bg-[#07111f] pl-3 font-medium text-ink-soft">Research simulation, not for dispatch</p>
    </div>
  );
}
