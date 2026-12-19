import { useEffect, useMemo, useState } from "react";
import { postJson } from "../api.js";
import SurrogatePanel from "../SurrogatePanel.jsx";
import { RISK_LABEL, etaModeLine, fmtLever } from "../ui.js";

/** Valley outcomes shown in Snow Lab, in display order (full road-network run). */
const TARGETS = [
  { key: "loading_snow_cm", label: "Fresh snow, heaviest 24 h", unit: "cm", primary: true },
  { key: "valley_snow_cm", label: "Snow at the valley floor", unit: "cm · period total" },
  { key: "valley_rain_mm", label: "Rain at the valley floor", unit: "mm" },
  { key: "median_effective_min", label: "Median journey to care", unit: "min" },
  { key: "p90_effective_min", label: "Slowest tenth, journey to care", unit: "min" },
  { key: "n_over_2h", label: "Settlements over 2 h from care", unit: "of 52", count: true },
  { key: "n_losing_access", label: "Settlements losing vehicle access", unit: "of 52", count: true },
];

function unitNote(key) {
  switch (key) {
    case "precip_multiplier":
      return "forecast precipitation";
    case "temperature_offset_c":
      return "from forecast";
    case "humidity_offset_pct":
      return "from forecast";
    case "duration_multiplier":
      return "of forecast window";
    case "orographic_gradient_pct_per_km":
      return "per km of elevation";
    default:
      return "";
  }
}

function Lever({ name, spec, value, onChange }) {
  const id = `lever-${name}`;
  const min = Number(spec.min);
  const max = Number(spec.max);
  const step = Number(spec.step) || 1;
  const dec = step < 1 ? (String(step).split(".")[1] || "").length : 0;
  const pct = Math.max(0, Math.min(100, ((Number(value) - min) / (max - min)) * 100));
  const changed = Math.abs(Number(value) - Number(spec.default)) > 1e-9;
  return (
    <div className="border-t border-ink/12 pt-3.5 first:border-t-0 first:pt-0">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="flex items-center gap-1.5 text-[12.5px] font-semibold leading-tight text-ink">
          {changed && <span className="inline-block h-1.5 w-1.5 rounded-full bg-signal" aria-hidden="true" />}
          {spec.label}
        </label>
        <span className="shrink-0 whitespace-nowrap font-mono text-[11px] font-medium text-ink">
          {fmtLever(name, value)}
          <span className="ml-1 text-[9px] font-normal uppercase tracking-[0.08em] text-ink-mute">
            {unitNote(name)}
          </span>
        </span>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="depth-slider mt-1.5"
        style={{ "--pct": `${pct}%`, "--fill": changed ? "#1f6a85" : "#16191c" }}
        aria-label={`${spec.label} (${spec.unit})`}
        aria-valuetext={`${fmtLever(name, value)} ${unitNote(name)}`}
      />
      <div className="mt-0.5 flex justify-between font-mono text-[8.5px] text-ink-mute" aria-hidden="true">
        <span>{fmtLever(name, min)}</span>
        <span>forecast as issued: {fmtLever(name, spec.default)}</span>
        <span>{fmtLever(name, max)}</span>
      </div>
      <p className="mt-1.5 text-[10.5px] leading-relaxed text-ink-mute">{spec.help}</p>
      <span className="sr-only">{`step ${step.toFixed(dec)}`}</span>
    </div>
  );
}

function OutcomeCard({ target, value, surro, unit }) {
  const shown =
    value == null || !Number.isFinite(Number(value))
      ? "—"
      : target.count
        ? `${Math.round(Number(value))}`
        : Number(value).toFixed(1);
  const surroShown =
    surro == null || !Number.isFinite(Number(surro))
      ? null
      : target.count
        ? `${Math.round(Number(surro))}`
        : Number(surro).toFixed(1);
  return (
    <div className="flex min-h-[92px] flex-col justify-between border border-ink/15 bg-paper-light/70 px-3 py-2.5">
      <p className="font-mono text-[8.5px] font-medium uppercase leading-snug tracking-[0.13em] text-ink-mute">
        {target.label}
      </p>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className="font-display text-[30px] font-semibold leading-none tracking-[-0.02em] text-ink">
          {shown}
        </span>
        <span className="font-mono text-[9px] font-medium uppercase tracking-[0.1em] text-ink-mute">
          {unit || target.unit}
        </span>
      </div>
      <p className="mt-1.5 font-mono text-[8.5px] uppercase leading-snug tracking-[0.1em] text-ink-mute/80">
        full road-network run{target.count ? " · rounded" : ""}
        {surroShown != null && (
          <span className="block normal-case tracking-normal">
            surrogate emulator: {surroShown} — comparison only
          </span>
        )}
      </p>
    </div>
  );
}

function Frame({ children }) {
  return (
    <div className="thin-scroll h-full overflow-y-auto bg-[#070c18]">
      <div className="mx-auto flex w-full max-w-[1180px] flex-col gap-3 px-3 py-4 sm:gap-4 sm:px-5 sm:py-6">
        {children}
      </div>
    </div>
  );
}

export default function SnowLabView({ meta, metaError, onRetryMeta, point, onApplyToMap, realSnow }) {
  const lab = meta?.storm_lab || null;
  const specs = lab?.param_specs || {};
  const features = useMemo(() => (lab ? lab.features || Object.keys(specs) : []), [lab, specs]);
  const defaults = useMemo(() => {
    const d = {};
    for (const k of features) d[k] = Number(specs[k]?.default ?? 0);
    return d;
  }, [features, specs]);

  const [params, setParams] = useState(null);
  const active = useMemo(() => {
    const out = {};
    for (const k of features) out[k] = Number(params?.[k] ?? defaults[k] ?? 0);
    return out;
  }, [params, features, defaults]);
  const paramKey = features.map((k) => active[k]).join("|");
  const isBaseline = features.every((k) => Math.abs(active[k] - defaults[k]) < 1e-9);

  // ---- valley-wide outlook: the full road-network run (surrogate beside it) -
  const [outlook, setOutlook] = useState(null);
  const [outlookState, setOutlookState] = useState({ loading: false, error: null });
  const [outlookSeq, setOutlookSeq] = useState(0);
  // ---- one point's route with this storm's fresh-snow depth ---------------
  const [route, setRoute] = useState(null);
  const [routeState, setRouteState] = useState({ loading: false, error: null });
  const [routeSeq, setRouteSeq] = useState(0);

  useEffect(() => {
    if (!lab) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setOutlookState((s) => ({ ...s, loading: true, error: null }));
      try {
        const data = await postJson("/v1/outlook", { storm_params: active }, controller.signal);
        if (!data || data.available === false) {
          throw new Error(data?.reason || "The valley outlook is not available on the backend.");
        }
        setOutlook(data);
        setOutlookState({ loading: false, error: null });
      } catch (e) {
        if (e.name === "AbortError") return;
        setOutlookState({ loading: false, error: e.message || "Outlook request failed" });
      }
    }, 300);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
    // paramKey captures every slider value; `active` itself is a new object each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab, paramKey, outlookSeq]);

  useEffect(() => {
    if (!lab) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setRouteState((s) => ({ ...s, loading: true, error: null }));
      try {
        // No snowfall_cm: the backend uses the fresh snow from the valley
        // outlook (full road-network run, or the labelled surrogate fallback)
        // as the lying snow for this point.
        const data = await postJson(
          "/v1/simulate",
          { lat: point.lat, lng: point.lng, storm_params: active },
          controller.signal
        );
        setRoute(data);
        setRouteState({ loading: false, error: null });
      } catch (e) {
        if (e.name === "AbortError") return;
        setRouteState({ loading: false, error: e.message || "Route request failed" });
      }
    }, 300);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab, point.lat, point.lng, paramKey, routeSeq]);

  if (metaError) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker text-signal">Snow Lab unavailable</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{metaError}</p>
          <button
            type="button"
            onClick={onRetryMeta}
            className="mt-3 border border-ink bg-ink px-3 py-1.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </section>
      </Frame>
    );
  }
  if (!lab) {
    return (
      <Frame>
        <section className="sheet p-5">
          <p className="kicker">Snow Lab</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">
            Waiting for the model metadata from the backend…
          </p>
          <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </section>
      </Frame>
    );
  }

  const model = outlook?.model || lab.surrogate || {};
  const pred = outlook?.prediction || null;
  const surroPred = outlook?.surrogate?.prediction || null;
  const outlookFallback = outlook?.fallback || {};
  const outlookIsFallback = outlook?.method === "surrogate_fallback" || outlookFallback.used === true;
  const outlookCmp = outlook?.comparison?.network_minus_surrogate || null;
  const nSett = pred?.n_settlements != null ? pred.n_settlements : 52;
  const nFac = pred?.n_facilities != null ? pred.n_facilities : null;
  const meanR2 = model.mean_heldout_r2 != null ? Number(model.mean_heldout_r2) : null;
  const busy = outlookState.loading || routeState.loading;
  const applyCm = pred ? Math.max(0, Math.min(100, Math.round(pred.loading_snow_cm))) : null;

  // Numbers for the closing card, read from the artifact's candidate list where
  // available (outlook.candidates, else meta's storm_lab.surrogate.candidates) so
  // the copy tracks real held-out scores instead of hard-coded ones.
  const candList = Array.isArray(outlook?.candidates)
    ? outlook.candidates
    : Object.entries(lab?.surrogate?.candidates || {}).map(([name, c]) => ({ name, ...c }));
  const boostedCand = candList.find((c) => c.kind === "boosted_trees") || candList.find((c) => c.selected) || null;
  const mlpCand = candList.find((c) => c.kind === "mlp") || null;
  const r2 = (v) => (v != null && Number.isFinite(Number(v)) ? Number(v).toFixed(3) : "—");
  const selectedR2 = boostedCand?.mean_heldout_r2 ?? model.mean_heldout_r2 ?? null;
  const mlpR2 = mlpCand?.mean_heldout_r2 ?? null;
  const surroFamily = model.family || lab?.surrogate?.family || "gradient boosting";
  const surroRuns = model.n_samples ?? lab?.surrogate?.n_samples ?? "—";

  return (
    <Frame>
      {/* ---------------- header ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="kicker text-signal">04 — Snow Lab · where the storm is designed</p>
            <h2 className="mt-2 font-display text-[32px] font-semibold leading-[1.0] tracking-[-0.02em] text-ink sm:text-[42px]">
              Change the storm, not the map
            </h2>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className="border border-ink/25 px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.16em] text-glacier-dark">
              Road network + surrogate
            </span>
            <a
              href="https://kangrilab.vercel.app"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 border border-violet/50 bg-violet/10 px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-[#e4dcff] transition hover:border-violet hover:bg-violet hover:text-[#12082b]"
              data-lab-link
            >
              Open KangriLAB ↗
            </a>
          </div>
        </div>
        <p className="mt-3 max-w-[80ch] text-[13px] leading-relaxed text-ink-soft">
          This is where the storm is designed. Five levers shift the bundled forecast baseline — the
          Open-Meteo snapshot the road-network runs and the surrogate were fitted to (the live
          current weather is shown on Forecast (03) and is not the baseline here) — more
          precipitation, a warmer column, a longer window. The headline valley outlook is the{" "}
          <strong className="font-semibold text-ink">full road-network run</strong>: the modified
          forecast is downscaled and turned into fresh snow, then Dijkstra runs from every mapped
          clinic and hospital over the drivable road graph to all {nSett} mapped settlements. It does
          not forecast the weather — the levers only modify the forecast baseline.
          A fitted{" "}
          <strong className="font-semibold text-ink">{surroFamily}</strong> surrogate emulator, trained
          on {surroRuns} full road-network runs, is reported beside it as a comparison and drives the
          live model panel below. A neural network (an MLP) was trained on the same runs and scored
          lower on held-out runs, so the boosted trees are the selected surrogate; the neural network
          is kept in the artifact and can be run live in the panel below. The storm&apos;s fresh snow
          becomes the lying snow the road graph reacts to: in the route check below, and on the
          Overview map if you send it there. This is the only place the Overview&apos;s snow amount
          can be changed — otherwise Overview shows the real forecast snow for the current hour.
        </p>
        <p className="mt-2 text-[12.5px] leading-relaxed text-ink-soft">
          Want the bigger lab?{" "}
          <a
            href="https://kangrilab.vercel.app"
            target="_blank"
            rel="noreferrer"
            className="font-medium text-[#c4b5fd] underline decoration-[#c4b5fd]/40 underline-offset-2 hover:text-white"
          >
            KangriLAB
          </a>{" "}
          runs the same model on more levers: a breaking-point sweep across precipitation, a boosted-trees vs
          neural-network race, response curves for every lever, and a one-tap hand-off to the citizen phone app.
        </p>
      </section>

      <div className="grid gap-3 sm:gap-4 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1.08fr)] lg:items-start">
        {/* ---------------- levers ---------------- */}
        <section className="sheet px-4 py-5 sm:px-6">
          <div className="flex items-baseline justify-between gap-3">
            <div>
              <p className="kicker">Storm levers</p>
              <h3 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-ink">
                Set the storm
              </h3>
            </div>
            <span
              className={`border px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] ${
                isBaseline ? "border-moss text-moss" : "border-glacier text-glacier-dark"
              }`}
            >
              {isBaseline ? "Forecast as issued" : "Modified"}
            </span>
          </div>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            Sliders are relative to the bundled forecast baseline (changed levers are dotted red). Values
            outside the trained box are not evaluated — each slider stops at the range the surrogate
            was fitted on.
          </p>
          <div className="mt-4 flex flex-col gap-3.5">
            {features.map((k) => (
              <Lever
                key={k}
                name={k}
                spec={specs[k]}
                value={active[k]}
                onChange={(v) => setParams({ ...active, [k]: v })}
              />
            ))}
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-ink/15 pt-3">
            <button
              type="button"
              onClick={() => setParams(null)}
              disabled={isBaseline}
              className="border border-ink bg-ink px-3 py-1.5 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal disabled:cursor-not-allowed disabled:border-ink/20 disabled:bg-transparent disabled:text-ink-mute"
            >
              Reset to forecast as issued
            </button>
            <span className="font-mono text-[9px] uppercase tracking-[0.1em] text-ink-mute">
              {isBaseline ? "No lever moved" : `${features.filter((k) => Math.abs(active[k] - defaults[k]) > 1e-9).length} of ${features.length} levers moved`}
            </span>
          </div>
        </section>

        {/* ---------------- surrogate output ---------------- */}
        <div className="flex min-w-0 flex-col gap-3 sm:gap-4">
          <section className="sheet relative overflow-hidden px-4 py-5 sm:px-6">
            {outlookState.loading && (
              <div className="absolute inset-x-0 top-0 z-10 h-[2px] overflow-hidden bg-ink/10" aria-hidden="true">
                <div className="load-bar" />
              </div>
            )}
            <div className="flex items-baseline justify-between gap-3">
              <div>
                <p className="kicker">What the full road-network run computes</p>
                <h3 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-ink">
                  Valley-wide outlook
                </h3>
              </div>
              <span className="flex items-center gap-1.5 font-mono text-[8.5px] uppercase tracking-[0.12em] text-ink-mute">
                <span className={`inline-block h-1.5 w-1.5 rounded-full ${busy ? "animate-pulse bg-ochre" : "bg-moss"}`} aria-hidden="true" />
                {busy ? "Evaluating" : "Up to date"}
              </span>
            </div>

            {/* pipeline strip: makes each layer's role explicit */}
            <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 border border-ink/15 bg-paper-dark/50 px-3 py-2 font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute" data-outlook-method={outlook?.method || ""}>
              <span>5 levers in</span>
              <span aria-hidden="true">→</span>
              <span className="font-semibold text-ink">
                {outlookIsFallback
                  ? `surrogate fallback · ${surroFamily}`
                  : `full road-network run · ${nSett} settlements`}
              </span>
              <span aria-hidden="true">→</span>
              <span>
                fresh snow{" "}
                <span className="font-semibold text-ink">
                  {pred ? `${Number(pred.loading_snow_cm).toFixed(1)} cm` : "…"}
                </span>
              </span>
              <span aria-hidden="true">→</span>
              <span>becomes the lying snow the road graph uses</span>
            </div>

            {outlookState.error && !outlook && (
              <div className="mt-4 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
                <p>Could not run the valley outlook: {outlookState.error}</p>
                <button
                  type="button"
                  onClick={() => setOutlookSeq((s) => s + 1)}
                  className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
                >
                  Retry
                </button>
              </div>
            )}

            {pred && (
              <>
                {/* primary output */}
                <div
                  className="relative mt-4 overflow-hidden rounded-[10px] border border-glacier/35 px-4 py-4 text-ink shadow-[0_24px_60px_-30px_rgba(56,189,248,0.55)]"
                  style={{
                    background:
                      "radial-gradient(120% 90% at 100% 0%, rgba(56,189,248,0.22) 0%, rgba(56,189,248,0) 55%), linear-gradient(160deg, #122040 0%, #0d1830 55%, #0a1222 100%)",
                  }}
                >
                  <span
                    className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-glacier via-[#818cf8] to-transparent"
                    aria-hidden="true"
                  />
                  <div className="relative flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
                    <div>
                      <p className="flex items-center gap-1.5 font-mono text-[8.5px] font-medium uppercase tracking-[0.16em] text-[#9ed9ff]">
                        <span className="inline-block h-1.5 w-1.5 rounded-full bg-glacier shadow-[0_0_8px_rgba(56,189,248,0.9)]" aria-hidden="true" />
                        {outlookIsFallback ? "Surrogate fallback estimate" : "Full road-network run"} · fresh snow in the heaviest 24 h
                      </p>
                      <div className="mt-2 flex items-end gap-2">
                        <span className="hero-num font-display text-[68px] font-semibold leading-[0.8] tracking-[-0.035em]">
                          {Number(pred.loading_snow_cm).toFixed(1)}
                        </span>
                        <span className="mb-1.5 font-mono text-[12px] font-medium uppercase tracking-[0.2em] text-ink-mute">
                          cm
                        </span>
                      </div>
                    </div>
                    <div className="max-w-[30ch] text-right">
                      <p className="font-mono text-[9px] uppercase leading-relaxed tracking-[0.1em] text-ink-soft">
                        {outlookIsFallback
                          ? `surrogate fallback · ${surroFamily} · ${surroRuns} runs`
                          : `road-network run · ${nSett} settlements${nFac ? ` · ${nFac} facilities` : ""}`}
                      </p>
                      <p className="mt-1 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-mute">
                        surrogate emulator: {surroFamily} · {surroRuns} runs
                        {meanR2 != null ? ` · held-out R² ${meanR2.toFixed(3)}` : ""}
                      </p>
                    </div>
                  </div>
                  <div className="relative mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3">
                    <p className="max-w-[50ch] text-[10.5px] leading-snug text-ink-soft">
                      {outlookIsFallback
                        ? "The full road-network run was unavailable, so this is the surrogate emulator's estimate, labelled as a fallback."
                        : "This is the road-network number. The route check below and the Overview map then use it as the lying snow on the road graph."}
                    </p>
                    <div className="flex flex-col items-start gap-1.5 sm:items-end">
                      <button
                        type="button"
                        onClick={() => onApplyToMap(pred.loading_snow_cm)}
                        className="rounded-md border border-glacier bg-glacier px-3 py-1.5 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-[#04121e] transition hover:border-white hover:bg-white"
                      >
                        Show {applyCm} cm on the Overview map →
                      </button>
                      {realSnow && (
                        <button
                          type="button"
                          onClick={() => onApplyToMap(realSnow.cm, "forecast")}
                          className="rounded-md border border-white/20 px-3 py-1.5 font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-ink-soft transition hover:border-white/50 hover:text-white"
                        >
                          Use real forecast snow ({realSnow.cm} cm) on the Overview map →
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                {/* other outputs */}
                <p className="mt-3.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink-mute">
                  More valley outcomes · same levers, same road-network run
                </p>
                <div className="mt-1.5 grid gap-2 sm:grid-cols-2">
                  {TARGETS.filter((t) => !t.primary).map((t) => (
                    <OutcomeCard
                      key={t.key}
                      target={t}
                      value={pred[t.key]}
                      surro={!outlookIsFallback ? surroPred?.[t.key] : null}
                      unit={t.count ? `of ${nSett}` : t.unit}
                    />
                  ))}
                </div>
                {outlookIsFallback && outlookFallback.label && (
                  <p className="mt-3 border-l-2 border-ochre bg-paper-dark/60 px-3 py-2 text-[11.5px] leading-snug text-ink-soft" data-outlook-fallback>
                    {outlookFallback.label}
                  </p>
                )}
                {surroPred && !outlookIsFallback && (
                  <p className="mt-3 border-l-2 border-ink/25 pl-3 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute" data-surrogate-compare>
                    Surrogate emulator at the same levers, comparison only:{" "}
                    <span className="text-ink-soft">{Number(surroPred.loading_snow_cm).toFixed(1)} cm</span> fresh snow ·{" "}
                    <span className="text-ink-soft">{Number(surroPred.n_losing_access).toFixed(1)}</span> of {nSett} losing access
                    {outlookCmp?.n_losing_access != null
                      ? ` · ${Number(outlookCmp.n_losing_access) > 0 ? "+" : ""}${Number(outlookCmp.n_losing_access).toFixed(1)} settlements vs the road-network run`
                      : ""}
                  </p>
                )}
                <p className="mt-3 text-[10.5px] leading-relaxed text-ink-mute">
                  Counts are from the full road-network run across the {nSett} mapped settlements and
                  are rounded to whole settlements. The road-network run is a fixed graph calculation,
                  not AI; the fitted surrogate emulator beside it is scored with cross-validation and
                  its predictions are clipped to the range seen in training.
                </p>
              </>
            )}
          </section>

          {/* ---------------- route check ---------------- */}
          <section className="sheet px-4 py-5 sm:px-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <p className="kicker">Route check · road graph, using this storm&apos;s fresh-snow depth</p>
                <h3 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-ink">
                  {point.label}
                </h3>
              </div>
              <span className="font-mono text-[10px] text-ink-mute">
                {point.lat.toFixed(4)}, {point.lng.toFixed(4)}
              </span>
            </div>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              The snow depth supplied here is the fresh snow from the valley outlook above — the full
              road-network run, or the labelled surrogate estimate if that run is unavailable. The
              route, the road closures and the response time then come from the road graph at that
              depth: the point chosen on the Overview map is run through{" "}
              <code className="font-mono text-[11px]">/v1/simulate</code>.
            </p>

            {routeState.error && !route && (
              <div className="mt-3 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
                <p>Could not run the route check: {routeState.error}</p>
                <button
                  type="button"
                  onClick={() => setRouteSeq((s) => s + 1)}
                  className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
                >
                  Retry
                </button>
              </div>
            )}

            {route && (
              <div className={`mt-4 border-t border-ink/15 pt-3 transition-opacity ${routeState.loading ? "opacity-60" : ""}`}>
                <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
                  <div className="flex items-end gap-2.5">
                    <span className="font-display text-[52px] font-semibold leading-[0.82] tracking-[-0.03em] text-ink">
                      {Number(route.snow_eta_min).toFixed(1)}
                    </span>
                    <span className="mb-1.5 font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-ink-mute">
                      min
                    </span>
                  </div>
                  <p className="font-mono text-[10px] uppercase leading-relaxed tracking-[0.08em] text-ink-soft">
                    clear {Number(route.baseline_eta_min).toFixed(1)} min
                    {route.delay_multiplier != null ? ` · ×${Number(route.delay_multiplier).toFixed(2)} delay` : ""}
                    <br />
                    lying snow for this storm{" "}
                    <span className="text-ink">{Number(route.request.snowfall_cm).toFixed(1)} cm</span>
                  </p>
                </div>
                <p className="mt-2.5 text-[12px] leading-snug text-ink">
                  <span className="font-semibold">{route.nearest_hub?.name || "—"}</span>
                  {route.nearest_hub?.type ? ` · ${route.nearest_hub.type}` : ""} ·{" "}
                  {RISK_LABEL[route.citizen_impact?.risk_level] || route.citizen_impact?.risk_level} risk
                </p>
                <p className="mt-1 text-[11.5px] leading-snug text-ink-soft">{route.citizen_impact?.road_status_text}</p>
                <p className="mt-2 border-l-2 border-glacier bg-glacier-soft/40 px-3 py-2 text-[11.5px] leading-snug text-ink-soft">
                  {etaModeLine(route)}
                </p>
                <p className="mt-2 font-mono text-[9px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
                  {route.request?.snowfall_basis}
                </p>
              </div>
            )}
          </section>
        </div>
      </div>

      {/* ---------------- inside the fitted model ---------------- */}
      <SurrogatePanel active={active} paramKey={paramKey} />

      {/* ---------------- what each layer is / isn't ---------------- */}
      <section className="sheet px-4 py-5 sm:px-7 sm:py-6">
        <p className="kicker">Read this before quoting a number</p>
        <h3 className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink">
          What the model does here — and what it does not
        </h3>
        <div className="mt-4 grid gap-x-8 gap-y-3.5 border-t border-ink/15 pt-4 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-glacier-dark">What the road-network run does</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              Five storm levers modify the bundled forecast baseline (the snapshot the model was
              fitted to, not the live weather); it is downscaled and turned into fresh
              snow, then Dijkstra runs from every mapped clinic and hospital over the drivable road
              graph to all {nSett} mapped settlements. Seven valley numbers come out (fresh snow,
              valley snow and rain, the median and slowest-tenth journey to care, and two settlement
              counts). It is a fixed graph calculation, not AI, and it does not forecast the weather.
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">What the surrogate does</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              A {surroFamily} surrogate fitted to {surroRuns} full road-network runs reproduces those
              runs in milliseconds (mean held-out R² {meanR2 != null ? meanR2.toFixed(3) : "—"}). It is
              reported beside the valley outlook as a comparison, drives the live model panel below and
              the stress bench in KangriLAB, and is shown as a labelled fallback only when the
              road-network run is unavailable. It reproduces the runs, not the real world.
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Boosted trees, with a neural net on the bench</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              The surrogate is an ensemble of boosted decision trees — no hidden layers of neurons.{" "}
              {mlpCand ? (
                <>
                  A real neural network (a multilayer perceptron) was trained on the same{" "}
                  {surroRuns} runs as the second candidate; its held-out mean R² is {r2(mlpR2)} against{" "}
                  {r2(selectedR2)} for the boosted trees, so it is not the selected surrogate. It is
                  visible and runnable in the panel above, for comparison only.
                </>
              ) : (
                <>
                  No neural network is bundled with this artifact: the only fitted candidate is the
                  boosted-tree surrogate above.
                </>
              )}
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Where AI stops</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              The valley outlook is the full road-network run, not AI. The surrogate emulator is the
              only AI here: it appears as the comparison line, in the model panel below and in the
              KangriLAB stress bench. A single point&apos;s route, closures and response time always
              come from the road graph directly, using this storm&apos;s fresh snow only as the depth.
              Overview and Real situation run the road graph on the real forecast snow (or on the
              depth you send over from here), with no AI.
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Evaluated live, not pre-recorded</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              Both layers ship with the backend and run on every request. The surrogate&apos;s
              cross-validated scores against the road-network runs, its error intervals and the
              uncertainty taxonomy are served by{" "}
              <code className="font-mono text-[10.5px]">/v1/validation</code> and shown in KangriLAB.
              These measure fidelity to the road-network model, not forecast skill or agreement with
              observations.
            </p>
          </div>
          <div>
            <h4 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink">Simulation only</h4>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-soft">
              Every output — road-network run or surrogate estimate — is a planning estimate from
              assumed speeds and closure thresholds, not operational advice, live road status or a
              guaranteed response time.
            </p>
          </div>
        </div>
      </section>
    </Frame>
  );
}
