import { Component } from "react";

/**
 * Last-resort UI boundary: if a render throws, show a readable paper card
 * instead of a blank dark page, and offer a reload.
 */
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    // Kept in the console for debugging; the UI stays calm.
    console.error("KangriNAV UI error:", error, info);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const message = String(this.state.error?.message || this.state.error || "Unknown error");
    return (
      <div className="flex min-h-full w-full items-center justify-center bg-[#070c18] p-4 font-sans">
        <section className="w-full max-w-[440px] border border-ink/20 bg-paper px-5 py-5 text-ink shadow-sheet">
          <p className="font-mono text-[9px] font-medium uppercase tracking-[0.24em] text-signal">
            KangriNAV · interface error
          </p>
          <h1 className="mt-2 font-display text-[26px] font-semibold leading-[1.05] tracking-[-0.02em]">
            Something in the dashboard broke
          </h1>
          <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-soft">
            The simulator stayed up — only this browser tab hit an unexpected error. Reloading
            rebuilds the view from the URL, including the point and snow depth you had selected.
          </p>
          <p className="mt-3 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 font-mono text-[10px] leading-snug text-signal-dark">
            {message}
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="mt-4 border border-ink bg-ink px-3 py-1.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Reload dashboard
          </button>
        </section>
      </div>
    );
  }
}
