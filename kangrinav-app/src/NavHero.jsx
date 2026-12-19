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
      ? "border-[#ee7d76]/55 bg-[#ee7d76]/[0.09] text-[#ffd7d7]"
      : reply?.kind === "error"
        ? "border-[#e9ae45]/50 bg-[#e9ae45]/[0.07] text-[#fde9b8]"
        : "border-glacier/40 bg-glacier/[0.08] text-ink-soft";

  return (
    <section className="px-4 pb-1" data-nav-card>
      <h1 className="sr-only">Tap the map where you are to route to care</h1>

      {/* ------------------------------- the map ------------------------------ */}
      <div
        className="relative -mx-4 h-[50svh] min-h-[320px] overflow-hidden border-b border-ink-line bg-[#07111f]"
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
          className="absolute left-3 top-3 z-[600] inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-ink-line bg-[#0a1626] px-3.5 text-[13.5px] font-semibold text-white transition-colors hover:border-glacier disabled:opacity-70"
        >
          <Crosshair />
          {locating ? "Locating…" : "Use my GPS"}
        </button>

        {/* hint */}
        <span className="pointer-events-none absolute right-3 top-3 z-[600] max-w-[46%] rounded-md bg-[#0a1626]/90 px-2.5 py-1.5 text-[12.5px] leading-snug text-ink">
          Tap the map to set where you are
        </span>

        {/* SOS: route to the nearest hospital only */}
        <button
          type="button"
          onClick={onSos}
          disabled={locating}
          data-sos-button
          aria-label="SOS: route to the nearest mapped hospital from your GPS position, or from the point you tapped"
          className="absolute bottom-3 right-3 z-[600] inline-flex min-h-[56px] items-center gap-2.5 rounded-lg bg-[#d63f37] px-4 text-white transition-colors hover:bg-[#e5534b] disabled:opacity-70"
        >
          <span className="font-display text-[22px] font-bold leading-none tracking-[0.04em]">SOS</span>
          <span className="text-left text-[13px] font-semibold leading-tight">
            Route to nearest
            <br />
            hospital
          </span>
        </button>
      </div>

      {/* real emergency: opens the phone's dialler; KangriNAV makes no call itself */}
      <div className="mt-3" data-real-emergency>
        <div className="grid grid-cols-2 gap-2">
          <a href="tel:112" data-call-emergency="112" className="btn border-[#e9ae45] bg-[#e9ae45] text-[#1a1303] hover:bg-white">
            Call 112
          </a>
          <a href="tel:108" data-call-emergency="108" className="btn border-[#e9ae45]/60 text-[#f3cd8b] hover:border-[#e9ae45]">
            Ambulance 108
          </a>
        </div>
        <p className="mt-2 text-[12.5px] leading-snug text-ink-soft">
          Real emergency? Call yourself. These open your phone&apos;s dialler, and this app alerts no one. Fire 101, police 100.
        </p>
      </div>

      {/* current point / active route */}
      <p className="mt-2.5 text-[13px] leading-snug text-ink-soft" data-nav-status>
        <span className="text-[11px] text-ink-mute">You · </span>
        <strong className="font-semibold text-ink">{place.name}</strong>
        {place.note ? <span className="text-ink-mute">: {place.note}</span> : null}
        <br />
        <span className="text-[11px] text-ink-mute">{routeLabel}</span>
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
          className="min-h-[44px] min-w-0 flex-1 rounded-md border border-white/15 bg-white/[0.05] px-3 text-[13.5px] text-ink placeholder:text-[#7d8ea8] focus:border-glacier focus:outline-none"
        />
        <button
          type="submit"
          className="btn min-h-[44px] shrink-0 border-glacier bg-glacier px-4 text-[#07111f] hover:bg-white"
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
            className="inline-flex min-h-[34px] items-center rounded-md border border-ink-line bg-white/[0.03] px-3 py-1 text-[11px] font-medium text-ink-soft transition hover:border-glacier/60 hover:text-white"
          >
            {c}
          </button>
        ))}
      </div>

      {reply && (
        <div
          className={`mt-2.5 rounded-md border px-3 py-2.5 ${replyTone}`}
          role="status"
          aria-live="polite"
          data-nav-reply
          data-kind={reply.kind || "info"}
        >
          <p className="text-[13px] leading-relaxed">{reply.text}</p>
          {Array.isArray(reply.suggestions) && reply.suggestions.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {reply.suggestions.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => onAsk(s)}
                  className="inline-flex min-h-[32px] items-center rounded-md border border-current/30 bg-white/[0.04] px-2.5 text-[11px] transition hover:bg-white/10"
                >
                  {s}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <details className="mt-3 text-[13px] leading-relaxed text-ink-soft">
        <summary className="cursor-pointer font-medium text-ink">Map key and how SOS works</summary>
      {/* map legend */}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px] text-ink-mute">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-full border-2 border-white bg-glacier" aria-hidden="true" />
          You
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded bg-glacier" aria-hidden="true" />
          Driven
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded bg-[#cf7be0]" aria-hidden="true" />
          Walked
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded bg-moss" aria-hidden="true" />
          Foot approach
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2 w-2 rounded-full bg-[#9bdcea]" aria-hidden="true" />
          Hospital / clinic
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-4 rounded-[2px] border border-dashed border-[#9bdcea]" aria-hidden="true" />
          Mapped area
        </span>
      </div>
        <p className="mt-2">
          SOS routes from the point you tapped. With no tapped point it reads your device&apos;s GPS, and it warns you if
          you are outside the mapped area. Tap a facility dot to route to that facility instead.
        </p>
      </details>
    </section>
  );
}
