/**
 * Left navigation rail (the KangriNAV digital-twin sidebar): brand and the
 * command-palette button on top, the six dashboard views, a short list of
 * workspace actions, and the simulation-only footer. On small screens the rail
 * slides in as a drawer and a compact top bar carries the brand and the menu
 * button.
 */

export const VIEWS = [
  { id: "overview", n: "01", label: "Overview" },
  { id: "situation", n: "02", label: "Real situation" },
  { id: "forecast", n: "03", label: "Forecast" },
  { id: "lab", n: "04", label: "Snow Lab" },
  { id: "datasets", n: "05", label: "Data" },
  { id: "data", n: "06", label: "Sources & limits" },
];

const BRAND_ARIA = "KangriNAV — Gulmarg winter emergency simulator. Back to Overview";

function Brand() {
  return (
    <span className="flex min-w-0 items-center gap-2.5">
      <span
        className="brand-mark flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px]"
        aria-hidden="true"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
          <path d="M3 18.5 9.6 7.2 13.3 13.6 15.8 9.6 21 18.5" stroke="#ffffff" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          <circle cx="18.4" cy="5.8" r="2" fill="#ffffff" />
        </svg>
      </span>
      <span className="flex min-w-0 flex-col items-start">
        <span className="font-display text-[16px] font-semibold leading-none tracking-[0.06em] text-[#f2f7ff]">
          Kangri
          <span className="bg-gradient-to-r from-[#7dd3fc] to-[#38bdf8] bg-clip-text text-transparent">NAV</span>
        </span>
        <span className="mt-1.5 font-mono text-[7px] font-medium uppercase leading-none tracking-[0.16em] text-[#7f92ad]">
          Gulmarg winter emergency simulator
        </span>
      </span>
    </span>
  );
}

function PaletteButton({ onOpenPalette, className = "" }) {
  return (
    <button
      type="button"
      onClick={onOpenPalette}
      aria-label="Open command palette"
      aria-keyshortcuts="Control+K Meta+K"
      title="Command palette · Ctrl/⌘ K"
      className={`flex shrink-0 items-center gap-0.5 rounded-md border border-white/10 px-2 py-1 font-mono text-[9px] font-medium tracking-[0.08em] text-[#9db0ca] transition hover:border-glacier/50 hover:text-white ${className}`}
    >
      <span aria-hidden="true">⌘</span>
      <span aria-hidden="true">K</span>
    </button>
  );
}

/** External link row for the sibling apps that share this model and API. */
function LinkRow({ label, hint, href }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="flex w-full shrink-0 items-center justify-between gap-2 rounded-md px-3 py-[6px] text-left text-[12.5px] font-medium leading-snug text-[#b6c5da] transition hover:bg-white/[0.06] hover:text-white"
    >
      <span className="min-w-0 truncate">{label}</span>
      <span className="shrink-0 font-mono text-[8.5px] tracking-[0.08em] text-[#63758f]" aria-hidden="true">
        {hint}
      </span>
    </a>
  );
}

function ToolRow({ label, hint, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full shrink-0 items-center justify-between gap-2 rounded-md px-3 py-[6px] text-left text-[12.5px] font-medium leading-snug text-[#b6c5da] transition hover:bg-white/[0.06] hover:text-white"
    >
      <span className="min-w-0 truncate">{label}</span>
      {hint && (
        <span className="shrink-0 font-mono text-[8.5px] tracking-[0.08em] text-[#63758f]" aria-hidden="true">
          {hint}
        </span>
      )}
    </button>
  );
}

export default function TopNav({
  view,
  onNavigate,
  onOpenPalette,
  mobileOpen = false,
  onOpenMenu,
  onCloseMenu,
  onOpenShortcuts,
  onPin,
  onUnpin,
  pinned = null,
  onCopyLink,
}) {
  const go = (id) => {
    onNavigate(id);
    if (onCloseMenu) onCloseMenu();
  };
  const act = (fn) => () => {
    if (onCloseMenu) onCloseMenu();
    if (fn) fn();
  };

  return (
    <>
      {/* ---------- compact top bar (small screens) ---------- */}
      <header className="relative z-[1150] flex h-12 shrink-0 items-center justify-between gap-3 border-b border-white/[0.07] bg-[#070c18] px-3 lg:hidden">
        <button type="button" onClick={() => go("overview")} aria-label={BRAND_ARIA} className="flex min-w-0 items-center text-left">
          <Brand />
        </button>
        <div className="flex shrink-0 items-center gap-1.5">
          <PaletteButton onOpenPalette={onOpenPalette} />
          <button
            type="button"
            onClick={onOpenMenu}
            aria-label="Open navigation menu"
            aria-expanded={mobileOpen}
            aria-controls="geoff-sidebar"
            className="flex h-8 w-8 items-center justify-center rounded-md border border-white/10 text-[#c2cee0] transition hover:border-white/30 hover:text-white"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
              <path d="M1.5 3h11M1.5 7h11M1.5 11h11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            </svg>
          </button>
        </div>
      </header>

      {/* ---------- drawer backdrop (small screens) ---------- */}
      {mobileOpen && (
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={onCloseMenu}
          className="fixed inset-0 z-[1250] cursor-default bg-black/60 backdrop-blur-[2px] lg:hidden"
        />
      )}

      {/* ---------- left rail ---------- */}
      <aside
        id="geoff-sidebar"
        className={`rail-bg fixed inset-y-0 left-0 z-[1300] flex w-[252px] max-w-[84vw] flex-col border-r border-white/[0.08] transition-transform duration-200 ease-out lg:static lg:z-auto lg:w-[236px] lg:shrink-0 lg:translate-x-0 lg:shadow-none lg:transition-none ${
          mobileOpen ? "translate-x-0 shadow-[24px_0_60px_-20px_rgba(0,0,0,0.9)]" : "-translate-x-full"
        }`}
      >
        <header className="flex items-start justify-between gap-2 px-4 pb-3 pt-5">
          <button type="button" onClick={() => go("overview")} aria-label={BRAND_ARIA} className="flex min-w-0 items-center text-left">
            <Brand />
          </button>
          <div className="flex shrink-0 items-center gap-1.5">
            <PaletteButton onOpenPalette={onOpenPalette} className="hidden lg:flex" />
            <button
              type="button"
              onClick={onCloseMenu}
              aria-label="Close navigation menu"
              className="flex h-7 w-7 items-center justify-center rounded-md border border-white/10 font-mono text-[13px] leading-none text-[#c2cee0] transition hover:border-white/30 hover:text-white lg:hidden"
            >
              ×
            </button>
          </div>
        </header>

        <nav
          aria-label="Dashboard views"
          className="thin-scroll flex min-h-0 flex-1 flex-col overflow-y-auto px-3 pb-4 pt-1"
        >
          {VIEWS.map((v) => {
            const on = view === v.id;
            return (
              <button
                key={v.id}
                type="button"
                aria-current={on ? "page" : undefined}
                onClick={() => go(v.id)}
                className={`relative flex w-full shrink-0 items-center gap-2.5 rounded-md px-3 py-[7px] text-left text-[13px] leading-snug transition ${
                  on
                    ? "bg-gradient-to-r from-glacier/25 via-glacier/10 to-transparent font-semibold text-white shadow-[inset_0_0_0_1px_rgba(56,189,248,0.28)]"
                    : "font-medium text-[#c2cee0] hover:bg-white/[0.06] hover:text-white"
                }`}
              >
                {on && (
                  <span
                    className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-full bg-glacier shadow-[0_0_10px_rgba(56,189,248,0.9)]"
                    aria-hidden="true"
                  />
                )}
                <span
                  className={`w-[15px] shrink-0 font-mono text-[8.5px] font-medium tracking-[0.06em] ${
                    on ? "text-[#8fd8ff]" : "text-[#5f7290]"
                  }`}
                  aria-hidden="true"
                >
                  {v.n}
                </span>
                <span className="min-w-0 flex-1 truncate">{v.label}</span>
              </button>
            );
          })}

          <p className="mb-1 mt-5 px-3 text-[11.5px] font-semibold tracking-[0.01em] text-[#dbe5f3]">
            Workspace
          </p>
          <ToolRow label="Command palette" hint="⌘K" onClick={act(onOpenPalette)} />
          <ToolRow label="Keyboard shortcuts" hint="?" onClick={act(onOpenShortcuts)} />
          {pinned ? (
            <ToolRow label="Clear pinned scenario" hint="P" onClick={act(onUnpin)} />
          ) : (
            <ToolRow label="Pin this scenario" hint="P" onClick={act(onPin)} />
          )}
          <ToolRow label="Copy share link" onClick={act(onCopyLink)} />

          <p className="mb-1 mt-5 px-3 text-[11.5px] font-semibold tracking-[0.01em] text-[#dbe5f3]">
            Same model, two branches
          </p>
          <LinkRow label="KangriNAV phone app" hint="↗" href="https://kangrinav.vercel.app" />
          <LinkRow label="KangriLAB storm designer" hint="↗" href="https://kangrilab.vercel.app" />
        </nav>

        <div className="border-t border-white/[0.07] px-4 py-3">
          <div className="flex items-center justify-between gap-2 font-mono text-[8px] font-medium uppercase tracking-[0.16em] text-[#8396b1]">
            <span className="flex items-center gap-1.5">
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-signal" aria-hidden="true" />
              Simulation only
            </span>
            <span className="text-[#5d6f89]">KangriNAV</span>
          </div>
          <p className="mt-1.5 text-[9.5px] leading-snug text-[#5d6f89]">
            Gulmarg · Baramulla · Jammu &amp; Kashmir
          </p>
        </div>
      </aside>
    </>
  );
}
