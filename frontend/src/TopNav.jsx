/** Top bar: GEOFF brand on the left, view tabs and the command palette on the right. */

export const VIEWS = [
  { id: "overview", n: "01", label: "Overview" },
  { id: "situation", n: "02", label: "Real situation" },
  { id: "forecast", n: "03", label: "Forecast" },
  { id: "lab", n: "04", label: "Snow Lab" },
  { id: "datasets", n: "05", label: "Data" },
  { id: "data", n: "06", label: "Sources & limits" },
];

export default function TopNav({ view, onNavigate, onOpenPalette }) {
  return (
    <header className="relative z-[1100] flex shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border-b border-paper/10 bg-[#0e1113] px-3 py-2 sm:px-4">
      <button
        type="button"
        onClick={() => onNavigate("overview")}
        className="flex min-w-0 items-center gap-2.5 text-left"
        aria-label="GEOFF — Gulmarg winter emergency simulator. Back to Overview"
      >
        <span className="inline-block h-2 w-2 shrink-0 rotate-45 bg-signal" aria-hidden="true" />
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="font-display text-[18px] font-semibold leading-none tracking-[-0.01em] text-paper">
            GEOFF
          </span>
          <span className="hidden font-mono text-[8px] font-medium uppercase tracking-[0.2em] text-paper/50 sm:inline">
            Gulmarg winter emergency simulator
          </span>
        </span>
      </button>

      <div className="flex w-full min-w-0 items-center gap-2 sm:w-auto sm:justify-end">
        <nav
          aria-label="Dashboard views"
          className="thin-scroll flex min-w-0 flex-1 items-center gap-1 overflow-x-auto pb-0.5 sm:flex-none sm:overflow-x-visible sm:pb-0"
        >
          {VIEWS.map((v) => {
            const on = view === v.id;
            return (
              <button
                key={v.id}
                type="button"
                aria-current={on ? "page" : undefined}
                onClick={() => onNavigate(v.id)}
                className={`flex shrink-0 items-baseline gap-1.5 border px-2 py-1.5 font-mono text-[9px] font-medium uppercase tracking-[0.12em] transition sm:px-3 sm:text-[9.5px] sm:tracking-[0.14em] ${
                  on
                    ? "border-paper bg-paper text-ink"
                    : "border-transparent text-paper/65 hover:border-paper/25 hover:text-paper"
                }`}
              >
                <span className={`text-[8px] ${on ? "text-signal" : "text-paper/35"}`} aria-hidden="true">
                  {v.n}
                </span>
                {v.label}
              </button>
            );
          })}
        </nav>
        <button
          type="button"
          onClick={onOpenPalette}
          aria-label="Open command palette"
          aria-keyshortcuts="Control+K Meta+K"
          title="Command palette · Ctrl/⌘ K"
          className="flex shrink-0 items-center gap-1 border border-paper/20 px-2 py-1.5 font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-paper/65 transition hover:border-paper/50 hover:text-paper"
        >
          <span aria-hidden="true">⌘</span>
          <span aria-hidden="true">K</span>
        </button>
      </div>
    </header>
  );
}
