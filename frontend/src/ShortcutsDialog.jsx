import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

/** Keyboard shortcut sheet, opened with "?" or from the command palette. */
const ROWS = [
  { keys: ["1", "…", "6"], label: "Switch between the six tabs" },
  { keys: ["⌘", "K"], alt: "Ctrl K", label: "Open the command palette" },
  { keys: ["P"], label: "Pin the current scenario for comparison (Overview)" },
  { keys: ["[", "]"], label: "Lower / raise lying snow by 5 cm (Overview)" },
  { keys: ["?"], label: "Show this shortcut list" },
  { keys: ["Esc"], label: "Close the palette or this sheet" },
];

export default function ShortcutsDialog({ open, onClose }) {
  const closeRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose?.();
      }
    };
    window.addEventListener("keydown", onKey);
    const t = window.setTimeout(() => closeRef.current?.focus(), 20);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.clearTimeout(t);
    };
  }, [open, onClose]);

  if (!open) return null;

  return createPortal(
    <div
      className="geoff-backdrop fixed inset-0 z-[2000] flex items-center justify-center bg-[#0e1113]/75 px-3 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Keyboard shortcuts"
        className="geoff-dialog w-full max-w-[460px] border border-ink/25 bg-paper text-ink shadow-[0_40px_90px_-30px_rgba(0,0,0,0.9)]"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-ink/15 px-4 py-3.5 sm:px-5">
          <div>
            <p className="kicker text-signal">GEOFF · keyboard</p>
            <h2 className="mt-1 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em]">
              Shortcuts
            </h2>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close shortcuts"
            className="border border-ink/30 px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
          >
            Esc ✕
          </button>
        </div>
        <ul className="divide-y divide-ink/10 px-4 py-1 sm:px-5">
          {ROWS.map((r) => (
            <li key={r.label} className="flex items-center justify-between gap-4 py-2.5">
              <span className="text-[12px] leading-snug text-ink-soft">{r.label}</span>
              <span className="flex shrink-0 items-center gap-1">
                {r.keys.map((k) => (
                  <kbd
                    key={k}
                    className="inline-grid min-w-[22px] place-items-center border border-ink/30 bg-paper-light px-1.5 py-0.5 font-mono text-[9px] font-medium text-ink shadow-[0_1px_0_rgba(22,25,28,0.2)]"
                  >
                    {k}
                  </kbd>
                ))}
                {r.alt && <span className="ml-1 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">or {r.alt}</span>}
              </span>
            </li>
          ))}
        </ul>
        <p className="border-t border-ink/15 bg-paper-dark/60 px-4 py-2.5 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-mute sm:px-5">
          Shortcuts pause while you type in a field. All numbers stay simulation estimates.
        </p>
      </div>
    </div>,
    document.body
  );
}
