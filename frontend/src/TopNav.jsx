import { useEffect, useRef, useState } from "react";

/**
 * Command bar: the six views in one row, search, and a single Tools menu that
 * holds everything that used to sit in the sidebar. Below `lg` the views move
 * into the same menu, so there is only ever one menu to open.
 */

export const VIEWS = [
  { id: "overview", n: "1", label: "Operations" },
  { id: "situation", n: "2", label: "Accessibility" },
  { id: "forecast", n: "3", label: "Environment" },
  { id: "lab", n: "4", label: "Snow Lab" },
  { id: "datasets", n: "5", label: "Infrastructure" },
  { id: "data", n: "6", label: "Model integrity" },
];

/** Ridge line over a snow line: the brand mark, drawn flat. */
export function Mark({ size = 24 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" className="shrink-0">
      <path d="M1.5 19 9 5.5l4.2 7.4 2.6-4.2L22.5 19" stroke="#f1f6fa" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
      <path d="M6 14.2h5.2M14.4 14.2h4" stroke="#56c4dc" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function SearchIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="7" cy="7" r="4.6" stroke="currentColor" strokeWidth="1.5" />
      <path d="m10.6 10.6 3.4 3.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function Item({ label, hint, onClick, href, current }) {
  const inner = (
    <>
      <span>{label}</span>
      {hint && <span className="font-mono text-[12px] text-ink-mute">{hint}</span>}
    </>
  );
  if (href) {
    return (
      <a className="menu-item" href={href} target="_blank" rel="noreferrer">
        {inner}
      </a>
    );
  }
  return (
    <button type="button" className={`menu-item ${current ? "bg-white/[0.07] text-white" : ""}`} aria-current={current ? "page" : undefined} onClick={onClick}>
      {inner}
    </button>
  );
}

export default function TopNav({
  view,
  onNavigate,
  onOpenPalette,
  mobileOpen: open = false,
  onOpenMenu,
  onCloseMenu,
  onOpenShortcuts,
  onPin,
  onUnpin,
  pinned = null,
  onCopyLink,
  onExport,
}) {
  const wrapRef = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (!wrapRef.current?.contains(e.target)) onCloseMenu?.();
    };
    const onKey = (e) => {
      if (e.key === "Escape") onCloseMenu?.();
    };
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onCloseMenu]);
  const act = (fn) => () => {
    onCloseMenu?.();
    fn?.();
  };

  return (
    <header className="bar">
      <button
        type="button"
        onClick={() => onNavigate("overview")}
        aria-label="KANGRI Operations, Gulmarg winter emergency simulator. Go to Operations"
        className="flex shrink-0 items-center gap-2.5"
      >
        <Mark />
        <span className="text-[17px] font-semibold tracking-[0.04em] text-white">KANGRI</span>
      </button>

      <nav aria-label="Views" className="hidden min-w-0 flex-1 items-stretch lg:flex">
        {VIEWS.map((v) => (
          <button key={v.id} type="button" className="bar-tab" aria-current={view === v.id ? "page" : undefined} onClick={() => onNavigate(v.id)}>
            {v.label}
          </button>
        ))}
      </nav>

      <span className="flex min-w-0 flex-1 items-center truncate text-[14px] text-ink-soft lg:hidden">
        {VIEWS.find((v) => v.id === view)?.label}
      </span>

      <div className="flex shrink-0 items-center gap-2">
        <button type="button" onClick={onOpenPalette} aria-label="Search places and actions" aria-keyshortcuts="Control+K Meta+K" className="btn-quiet">
          <SearchIcon />
          <span className="hidden xl:inline">Search</span>
          <span className="hidden font-mono text-[12px] text-ink-mute xl:inline">Ctrl K</span>
        </button>
        <div className="relative" ref={wrapRef}>
          <button
            type="button"
            onClick={open ? onCloseMenu : onOpenMenu}
            aria-expanded={open}
            aria-haspopup="true"
            className={`btn-quiet ${open ? "border-ink-mute text-white" : ""}`}
          >
            <span className="hidden lg:inline">Tools</span>
            <span className="lg:hidden">Menu</span>
          </button>
          {open && (
            <div className="menu">
              <div className="mb-2 border-b border-ink-line pb-2 lg:hidden">
                {VIEWS.map((v) => (
                  <Item key={v.id} label={v.label} current={view === v.id} onClick={act(() => onNavigate(v.id))} />
                ))}
              </div>
              {pinned ? (
                <Item label="Clear pinned scenario" onClick={act(onUnpin)} />
              ) : (
                <Item label="Pin this scenario" hint="P" onClick={act(onPin)} />
              )}
              <Item label="Copy scenario link" onClick={act(onCopyLink)} />
              <Item label="Export as CSV" onClick={act(() => onExport?.("csv"))} />
              <Item label="Keyboard shortcuts" hint="?" onClick={act(onOpenShortcuts)} />
              <div className="mt-2 border-t border-ink-line pt-2">
                <Item label="KangriNAV phone app" hint="new tab" href="https://kangrinav.vercel.app" />
                <Item label="KangriLAB research" hint="new tab" href="https://kangrilab.vercel.app" />
              </div>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
