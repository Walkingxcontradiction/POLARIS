import NavMap from "./Navigate.jsx";

/**
 * The citizen map card: the map, "Use my GPS", SOS, and the plain-words
 * navigation bar. Owns no data — the app passes in the active point, route,
 * hubs and the current reply so everything here follows the same simulation.
 */

const CHIPS = ["Nearest hospital", "Gondola Phase 1", "Where am I", "How deep is the snow?", "Help"];

function Crosshair() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="shrink-0">
      <circle cx="12" cy="12" r="6.5" stroke="currentColor" strokeWidth="2" />
      <circle cx="12" cy="12" r="1.8" fill="currentColor" />
      <path d="M12 2v4M12 18v4M2 12h4M18 12h4" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

export default function NavHero({
  hubs,
  place,
  route,
  destHub,
  careHub,
  routeLoading,
  view,
  onPick,
  onHub,
  locating,
  onGps,
  onSos,
  ask,
  setAsk,
  onAsk,
  reply,
  navDest,
  destInfo,
}) {
  const routeLabel =
    navDest === "hospital"
      ? "SOS route · "
      : navDest !== "care"
        ? "Route to the facility you picked · "
        : "Route to care · ";
  const destKindLabel =
    destInfo?.kind === "hospital"
      ? "nearest hospital"
      : destInfo?.kind === "hub"
        ? "the facility you picked"
        : "best mapped place for care";
  const replyTone =
    reply?.kind === "sos"
      ? "border-[#fb7185]/55 bg-[#fb7185]/[0.09] text-[#ffd7d7]"
      : reply?.kind === "error"
        ? "border-[#fbbf24]/50 bg-[#fbbf24]/[0.07] text-[#fde9b8]"
        : "border-glacier/40 bg-glacier/[0.08] text-ink-soft";

  return (
    <section className="sheet relative overflow-hidden px-4 pb-4 pt-4" data-nav-card>
      <span
        className="pointer-events-none absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r from-[#7dd3fc] via-glacier to-violet"
        aria-hidden="true"
      />
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="kicker text-[#8fd8ff]">Step 1 · Where you are, and the way to help</p>
          <h2 className="mt-1 font-display text-[19px] font-semibold leading-tight tracking-[-0.01em] text-white">
            Tap the map where you are
          </h2>
        </div>
        <span className="chip mt-1 shrink-0 border-white/15 text-ink-soft">Simulation only</span>
      </div>

      {/* ------------------------------- the map ------------------------------ */}
      <div
        className="relative mt-3 h-[322px] w-full overflow-hidden rounded-[12px] border border-white/12 bg-[#070c18]"
        data-nav-map
      >
        <NavMap
          hubs={hubs}
          origin={{ lat: place.lat, lng: place.lng, name: place.name }}
          route={route}
          destHub={destHub}
          careHub={careHub}
          view={view}
          onPick={onPick}
          onHub={onHub}
        />

        {/* Use my GPS */}
        <button
          type="button"
          onClick={onGps}
          disabled={locating}
          data-nav-gps
          className="absolute left-2 top-2 z-[600] inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-white/25 bg-[#0a1426]/90 px-3 font-mono text-[9px] font-semibold uppercase tracking-[0.1em] text-white shadow-[0_10px_24px_-12px_rgba(0,0,0,0.9)] backdrop-blur-sm transition hover:border-glacier disabled:opacity-70"
        >
          <Crosshair />
          {locating ? "Locating…" : "Use my GPS"}
        </button>

        {/* hint */}
        <span className="pointer-events-none absolute bottom-2 left-2 z-[600] max-w-[44%] rounded-md bg-[#0a1426]/80 px-2 py-1 font-mono text-[8px] uppercase leading-snug tracking-[0.08em] text-white/80">
          Tap the map = you are here
        </span>

        {/* SOS: route to the nearest hospital only */}
        <button
          type="button"
          onClick={onSos}
          disabled={locating}
          data-sos-button
          aria-label="SOS: route to the nearest mapped hospital from your GPS position, or from the point you tapped"
          className="absolute bottom-2 right-2 z-[600] inline-flex min-h-[54px] items-center gap-2 rounded-[12px] border-2 border-white/75 bg-[#e11d48] px-3.5 text-white shadow-[0_14px_30px_-10px_rgba(225,29,72,0.9)] transition hover:bg-[#f43f5e] disabled:opacity-70"
        >
          <span className="font-display text-[22px] font-bold leading-none tracking-[0.04em]">SOS</span>
          <span className="text-left font-mono text-[7.5px] font-semibold uppercase leading-[1.35] tracking-[0.1em]">
            Route to nearest
            <br />
            hospital →
          </span>
        </button>
      </div>

      {/* real emergency: opens the phone's dialler; KangriNAV makes no call itself */}
      <div className="mt-2 rounded-[10px] border border-[#fbbf24]/45 bg-[#fbbf24]/[0.07] px-3 py-2.5" data-real-emergency>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-[11.5px] font-medium leading-snug text-[#fde9b8]">
            Real emergency? KangriNAV only routes. Call the local emergency service yourself.
          </p>
          <div className="flex items-center gap-1.5">
            <a
              href="tel:112"
              data-call-emergency="112"
              className="inline-flex min-h-[38px] items-center justify-center rounded-[10px] border border-[#fbbf24] bg-[#fbbf24] px-3 font-mono text-[9px] font-semibold uppercase tracking-[0.1em] text-[#1a1303] transition hover:bg-white"
            >
              Call 112
            </a>
            <a
              href="tel:108"
              data-call-emergency="108"
              className="inline-flex min-h-[38px] items-center justify-center rounded-[10px] border border-white/25 bg-white/[0.06] px-3 font-mono text-[9px] font-semibold uppercase tracking-[0.1em] text-ink transition hover:border-[#fbbf24]"
            >
              Ambulance 108
            </a>
          </div>
        </div>
        <p className="mt-1.5 font-mono text-[7.5px] uppercase leading-relaxed tracking-[0.07em] text-ink-mute">
          These buttons open your phone&apos;s dialler. KangriNAV does not place the call, alert or dispatch
          anyone. 112 is India&apos;s ERSS emergency number (J&amp;K); ambulance 108, fire 101, police 100.
        </p>
      </div>

      {/* map legend */}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[8px] uppercase tracking-[0.07em] text-ink-mute">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-full border-2 border-white bg-glacier" aria-hidden="true" />
          You
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded bg-glacier" aria-hidden="true" />
          Driven
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded bg-[#e879f9]" aria-hidden="true" />
          Walked
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded bg-moss" aria-hidden="true" />
          Foot approach
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2 w-2 rounded-full bg-[#7dd3fc]" aria-hidden="true" />
          Hospital / clinic
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-4 rounded-[2px] border border-dashed border-[#7dd3fc]" aria-hidden="true" />
          Mapped area
        </span>
      </div>

      {/* current point / active route */}
      <p className="mt-2.5 text-[12px] leading-snug text-ink-soft" data-nav-status>
        <span className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">You · </span>
        <strong className="font-semibold text-ink">{place.name}</strong>
        {place.note ? <span className="text-ink-mute"> — {place.note}</span> : null}
        <br />
        <span className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">{routeLabel}</span>
        {navDest === "care" && careHub ? (
          <>
            <strong className="font-semibold text-ink">{careHub.name}</strong>
            <span className="text-ink-mute"> (best mapped place for care)</span>
          </>
        ) : destInfo ? (
          <>
            <strong className="font-semibold text-ink">{destInfo.hub.name}</strong>
            <span className="text-ink-mute"> ({destKindLabel})</span>
          </>
        ) : (
          <span className="text-ink-mute">
            {routeLoading ? "working out the route…" : "the route is not available for this request."}
          </span>
        )}
      </p>

      {/* --------------------------- plain-words ask -------------------------- */}
      <form
        className="mt-3 flex items-stretch gap-2"
        data-nav-ask
        onSubmit={(e) => {
          e.preventDefault();
          onAsk(ask);
        }}
      >
        <label htmlFor="nav-ask" className="sr-only">
          Say where to go or ask a question in plain words
        </label>
        <input
          id="nav-ask"
          type="text"
          inputMode="text"
          autoComplete="off"
          enterKeyHint="go"
          value={ask}
          onChange={(e) => setAsk(e.target.value)}
          placeholder='Ask: "nearest hospital", "I am at Gondola Phase 1"'
          className="min-h-[44px] min-w-0 flex-1 rounded-[10px] border border-white/15 bg-white/[0.05] px-3 text-[13px] text-ink placeholder:text-[#7d8ea8] focus:border-glacier focus:outline-none"
        />
        <button
          type="submit"
          className="btn min-h-[44px] shrink-0 border-glacier bg-glacier px-4 text-[#04121e] hover:bg-white"
        >
          Go
        </button>
      </form>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {CHIPS.map((c) => (
          <button
            key={c}
            type="button"
            onClick={() => onAsk(c)}
            className="inline-flex min-h-[34px] items-center rounded-full border border-white/12 bg-white/[0.03] px-3 py-1 font-mono text-[8.5px] font-medium uppercase tracking-[0.08em] text-ink-soft transition hover:border-glacier/60 hover:text-white"
          >
            {c}
          </button>
        ))}
      </div>

      {reply && (
        <div
          className={`mt-2.5 rounded-[10px] border px-3 py-2.5 ${replyTone}`}
          role="status"
          aria-live="polite"
          data-nav-reply
          data-kind={reply.kind || "info"}
        >
          <p className="text-[12px] leading-relaxed">{reply.text}</p>
          {Array.isArray(reply.suggestions) && reply.suggestions.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {reply.suggestions.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => onAsk(s)}
                  className="inline-flex min-h-[32px] items-center rounded-full border border-current/30 bg-white/[0.04] px-2.5 font-mono text-[8.5px] uppercase tracking-[0.06em] transition hover:bg-white/10"
                >
                  {s}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <p className="mt-2.5 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
        The bar reads place and facility names plus a few commands — nearest hospital, where am I, snow
        depth, reset — with a small rule-based parser on this device, not an AI model. Tap a facility dot
        to route to it. <strong className="text-ink-soft">SOS routes from a point you tapped on the map;
        with no tapped point it reads your device&apos;s real GPS</strong> and warns if you are outside the
        mapped area (for example not in India, or not in Jammu &amp; Kashmir). It draws a route only:
        KangriNAV does not call, alert or dispatch anyone — use the Call 112 button above to open your
        phone&apos;s dialler in a real emergency. Facility positions are OpenStreetMap community records
        checked against OSM (a record there does not confirm the facility is open or staffed); the line
        is the modelled route at this depth, not live road status.
      </p>
    </section>
  );
}
