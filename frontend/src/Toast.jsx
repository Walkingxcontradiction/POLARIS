/** Single transient status message shown above everything, announced politely. */
export default function Toast({ toast }) {
  if (!toast) return null;
  return (
    <div
      className="pointer-events-none fixed inset-x-0 bottom-5 z-[2300] flex justify-center px-4"
      role="status"
      aria-live="polite"
    >
      <div
        key={toast.id}
        className="geoff-toast flex items-center gap-2 border border-ink/25 bg-paper px-3.5 py-2 font-mono text-[9.5px] font-semibold uppercase tracking-[0.12em] text-ink shadow-sheet"
      >
        <span className="inline-block h-1.5 w-1.5 shrink-0 rotate-45 bg-signal" aria-hidden="true" />
        {toast.text}
      </div>
    </div>
  );
}
