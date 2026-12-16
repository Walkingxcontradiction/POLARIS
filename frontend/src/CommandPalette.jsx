import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

/**
 * GEOFF command palette: jump to any tab, pick a reference place, set a snow
 * depth, or run an action (share link, pin scenario, export, shortcuts).
 * Opens with Ctrl/⌘+K or the TopNav button.
 */
export default function CommandPalette({ open, onClose, commands, apiStatus }) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    setQuery("");
    setActive(0);
    const t = window.setTimeout(() => inputRef.current?.focus(), 20);
    return () => window.clearTimeout(t);
  }, [open]);

  const filtered = useMemo(() => {
    const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
    if (!tokens.length) return commands;
    return commands.filter((c) => {
      const hay = `${c.label} ${c.group} ${c.hint || ""} ${c.keywords || ""}`.toLowerCase();
      return tokens.every((t) => hay.includes(t));
    });
  }, [commands, query]);

  useEffect(() => {
    setActive(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    document.getElementById(`cmd-opt-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  if (!open) return null;

  const run = (cmd) => {
    if (!cmd) return;
    onClose?.();
    // Let the palette unmount before the command navigates or opens a dialog.
    window.setTimeout(() => cmd.run?.(), 0);
  };

  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => (filtered.length ? (i + 1) % filtered.length : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => (filtered.length ? (i - 1 + filtered.length) % filtered.length : 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      run(filtered[active]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose?.();
    } else if (e.key === "Home") {
      e.preventDefault();
      setActive(0);
    } else if (e.key === "End") {
      e.preventDefault();
      setActive(Math.max(0, filtered.length - 1));
    }
  };

  let lastGroup = null;
  const items = filtered.map((c, i) => {
    const header = c.group !== lastGroup ? c.group : null;
    lastGroup = c.group;
    const on = i === active;
    return (
      <div key={c.id}>
        {header && (
          <div
            role="presentation"
            className="px-5 pb-1 pt-3 font-mono text-[8px] font-semibold uppercase tracking-[0.2em] text-ink-mute"
          >
            {header}
          </div>
        )}
        <div
          id={`cmd-opt-${i}`}
          role="option"
          aria-selected={on}
          data-cmd-id={c.id}
          data-cmd-group={c.group}
          onMouseEnter={() => setActive(i)}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => run(c)}
          className={`mx-2 flex cursor-pointer items-center justify-between gap-3 px-2.5 py-2 transition-colors ${
            on ? "bg-ink text-paper" : "text-ink hover:bg-paper-dark/70"
          }`}
        >
          <span className="min-w-0">
            <span className="block text-[12px] font-medium leading-snug">{c.label}</span>
            {c.hint && (
              <span className={`block font-mono text-[9px] leading-snug ${on ? "text-paper/60" : "text-ink-mute"}`}>
                {c.hint}
              </span>
            )}
          </span>
          {on && (
            <span className="shrink-0 font-mono text-[10px] text-paper/60" aria-hidden="true">
              ↵
            </span>
          )}
        </div>
      </div>
    );
  });

  const statusText =
    apiStatus?.state === "ok"
      ? `API connected${apiStatus.ms != null ? ` · ${apiStatus.ms} ms` : ""}`
      : apiStatus?.state === "error"
        ? "API unreachable"
        : "API checking…";

  return createPortal(
    <div
      className="geoff-backdrop fixed inset-0 z-[2000] flex items-start justify-center bg-[#0e1113]/75 px-3 pt-[10vh] backdrop-blur-sm"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="geoff-dialog w-full max-w-[600px] overflow-hidden border border-ink/25 bg-paper text-ink shadow-[0_40px_90px_-30px_rgba(0,0,0,0.9)]"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-ink/15 px-4 py-3">
          <span className="shrink-0 font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-signal">
            GEOFF
          </span>
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            aria-controls="cmd-listbox"
            aria-activedescendant={filtered[active] ? `cmd-opt-${active}` : undefined}
            aria-autocomplete="list"
            aria-label="Search commands"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Jump to a tab, place, snow depth or action…"
            className="min-w-0 flex-1 bg-transparent font-sans text-[14px] text-ink outline-none placeholder:text-ink-mute/80"
            spellCheck="false"
            autoComplete="off"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close command palette"
            className="shrink-0 border border-ink/25 px-1.5 py-0.5 font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute transition hover:border-ink hover:text-ink"
          >
            Esc
          </button>
        </div>
        <div
          id="cmd-listbox"
          role="listbox"
          aria-label="Commands"
          className="thin-scroll max-h-[55vh] overflow-y-auto pb-2"
        >
          {filtered.length === 0 ? (
            <p className="px-4 py-8 text-center font-mono text-[10px] uppercase tracking-[0.14em] text-ink-mute">
              No matching command
            </p>
          ) : (
            items
          )}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-ink/15 bg-paper-dark/60 px-4 py-2 font-mono text-[8px] uppercase tracking-[0.12em] text-ink-mute">
          <span>↑↓ move · ↵ run · Esc close</span>
          <span className="flex items-center gap-1.5" data-api-status={apiStatus?.state || "checking"}>
            <span
              className={`inline-block h-1.5 w-1.5 rounded-full ${
                apiStatus?.state === "ok"
                  ? "bg-moss"
                  : apiStatus?.state === "error"
                    ? "bg-signal"
                    : "animate-pulse bg-ochre"
              }`}
              aria-hidden="true"
            />
            {statusText}
          </span>
        </div>
      </div>
    </div>,
    document.body
  );
}
