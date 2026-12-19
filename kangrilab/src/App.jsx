import { useEffect, useMemo, useRef, useState } from "react";
import { getJson, postJson } from "./api.js";
import StressBench from "./StressBench.jsx";
import CoreBench from "./CoreBench.jsx";
import ValleyMaps from "./ValleyMaps.jsx";

/** The citizen app this lab feeds. A shared scenario link opens it on the map. */
const NAV_URL = "https://kangrinav.vercel.app";
/** The map-first KangriNAV dashboard: the same engine and forecast, as a live twin. */
const TWIN_URL = "https://kangrinav-twin.vercel.app";
const NAV_POINT = { lat: 34.049, lng: 74.3921, label: "Gulmarg Market" };

/** Lever that the breaking-point sweep pushes through its whole trained range. */
const SWEEP_LEVER = "precip_multiplier";
const SWEEP_POINTS = 13;
/**
 * Thresholds the sweep looks for. The full road-network run covers 52 mapped
 * settlements, so the access break is half the mapped valley (26 of 52). The
 * sweep calls /v1/outlook and gets the full road-network number at each
 * precipitation setting.
 */
const ACCESS_LIMIT = 26;
const SLOW_LIMIT_MIN = 120;

/**
 * Outcomes shown in the lab. `n_over_4h` is deliberately never displayed
 * anywhere: that head is a constant in the fitted model.
 */
const TARGETS = {
  loading_snow_cm: { label: "Fresh snow · heaviest 24 h", short: "Fresh snow", unit: "cm", dec: 1, color: "#38bdf8" },
  valley_snow_cm: { label: "Snow at the valley floor", short: "Valley snow", unit: "cm", dec: 1, color: "#7dd3fc" },
  valley_rain_mm: { label: "Rain at the valley floor", short: "Valley rain", unit: "mm", dec: 1, color: "#34d399" },
  median_effective_min: { label: "Median journey to care", short: "Median to care", unit: "min", dec: 1, color: "#fbbf24" },
  p90_effective_min: { label: "Slowest tenth, journey to care", short: "Slowest 10%", unit: "min", dec: 1, color: "#fb923c" },
  n_over_2h: { label: "Settlements over 2 h from care", short: "Over 2 h", unit: "of 52", dec: 0, color: "#f43f5e" },
  n_losing_access: { label: "Settlements losing vehicle access", short: "Losing access", unit: "of 52", dec: 0, color: "#f0563a" },
};
const SHOWN = Object.keys(TARGETS);
const TILES = SHOWN.filter((k) => k !== "loading_snow_cm");

const SWEEP_METRICS = [
  { key: "n_losing_access", label: "Settlements losing access", unit: "of 52", threshold: ACCESS_LIMIT, thresholdLabel: `break point · ${ACCESS_LIMIT} of 52` },
  { key: "p90_effective_min", label: "Slowest tenth · journey to care", unit: "min", threshold: SLOW_LIMIT_MIN, thresholdLabel: `2 h line` },
  { key: "loading_snow_cm", label: "Fresh snow · heaviest 24 h", unit: "cm", threshold: null },
];

const CURVE_METRICS = ["loading_snow_cm", "p90_effective_min", "n_losing_access"];

const PRESETS = [
  { id: "issued", name: "Forecast as issued", note: "Every lever at zero", params: {} },
  { id: "blizzard", name: "Blizzard", note: "×2.2 precip · −3 °C · longer", params: { precip_multiplier: 2.2, temperature_offset_c: -3, humidity_offset_pct: 6, duration_multiplier: 1.2, orographic_gradient_pct_per_km: 20 } },
  { id: "warmwet", name: "Warm & wet", note: "Rain instead of snow low down", params: { precip_multiplier: 1.8, temperature_offset_c: 4, humidity_offset_pct: 8, duration_multiplier: 1.4 } },
  { id: "siege", name: "Long siege", note: "Same storm, twice as long", params: { precip_multiplier: 1.4, temperature_offset_c: -1, duration_multiplier: 2.0, orographic_gradient_pct_per_km: 10 } },
  { id: "freeze", name: "Deep freeze", note: "Cold column · high terrain loads first", params: { precip_multiplier: 1.5, temperature_offset_c: -6, humidity_offset_pct: -5, duration_multiplier: 1.3, orographic_gradient_pct_per_km: 30 } },
];

function fmtLever(key, v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  const signed = (d) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(d)}`;
  switch (key) {
    case "precip_multiplier":
      return `${n.toFixed(2)}×`;
    case "temperature_offset_c":
      return `${signed(1)} °C`;
    case "humidity_offset_pct":
      return `${signed(0)} %`;
    case "duration_multiplier":
      return `${n.toFixed(2)}×`;
    case "orographic_gradient_pct_per_km":
      return `${n.toFixed(0)} %`;
    default:
      return String(n);
  }
}

function unitNote(key) {
  switch (key) {
    case "precip_multiplier":
      return "precip";
    case "temperature_offset_c":
      return "of column";
    case "humidity_offset_pct":
      return "humidity";
    case "duration_multiplier":
      return "of window";
    case "orographic_gradient_pct_per_km":
      return "per km";
    default:
      return "";
  }
}

const fmtVal = (key, v) => {
  const t = TARGETS[key];
  if (v == null || !Number.isFinite(Number(v))) return "—";
  return Number(v).toFixed(t?.dec ?? 1);
};
const clampToSpec = (spec, v) => Math.min(Number(spec.max), Math.max(Number(spec.min), Number(v)));

/** Linear interpolation along a sorted x/y series (for marker dots and crossings). */
function interpolate(xs, ys, x) {
  if (!Array.isArray(xs) || !Array.isArray(ys) || xs.length === 0) return null;
  if (x <= xs[0]) return ys[0];
  if (x >= xs[xs.length - 1]) return ys[ys.length - 1];
  for (let i = 1; i < xs.length; i++) {
    if (x <= xs[i]) {
      const t = (x - xs[i - 1]) / (xs[i] - xs[i - 1] || 1);
      return ys[i - 1] + t * (ys[i] - ys[i - 1]);
    }
  }
  return ys[ys.length - 1];
}

/** First x where the series crosses `threshold` upward, interpolated. */
function crossing(points, key, threshold) {
  if (!points?.length) return null;
  if (points[0][key] >= threshold) return { x: points[0].x, already: true };
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1];
    const b = points[i];
    if (a[key] < threshold && b[key] >= threshold) {
      const t = (threshold - a[key]) / (b[key] - a[key] || 1);
      return { x: a.x + t * (b.x - a.x), already: false };
    }
  }
  return null;
}

/* ------------------------------------------------------------------ chart */

function Chart({ xs, ys, color, format, markerX, markerColor, markerLabel, threshold, thresholdLabel, breakX, breakLabel, ariaLabel }) {
  const W = 340;
  const H = 128;
  const L = 8;
  const R = 8;
  const T = 12;
  const B = 22;
  const safe = ys.map((v) => (Number.isFinite(Number(v)) ? Number(v) : 0));
  let lo = Math.min(...safe);
  let hi = Math.max(...safe);
  if (threshold != null) {
    lo = Math.min(lo, threshold);
    hi = Math.max(hi, threshold);
  }
  if (hi - lo < 1e-9) hi = lo + 1;
  const pad = (hi - lo) * 0.1;
  const y0 = lo - pad;
  const y1 = hi + pad;
  const x0 = xs[0];
  const x1 = xs[xs.length - 1];
  const sx = (x) => L + ((x - x0) / (x1 - x0 || 1)) * (W - L - R);
  const sy = (y) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
  const line = xs.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(1)},${sy(safe[i]).toFixed(1)}`).join(" ");
  const area = `${line} L${sx(xs[xs.length - 1]).toFixed(1)},${sy(y0).toFixed(1)} L${sx(xs[0]).toFixed(1)},${sy(y0).toFixed(1)} Z`;
  const my = markerX != null ? interpolate(xs, safe, markerX) : null;
  const gid = `g-${String(color).replace("#", "")}-${Math.round(W + H)}`;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={ariaLabel}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.32" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {/* horizontal guides: top, threshold, baseline */}
      <line x1={L} x2={W - R} y1={sy(y1)} y2={sy(y1)} stroke="rgba(255,255,255,0.08)" strokeWidth="1" />
      {threshold != null && (
        <>
          <line x1={L} x2={W - R} y1={sy(threshold)} y2={sy(threshold)} stroke="rgba(240,86,58,0.7)" strokeWidth="1" strokeDasharray="4 4" />
          <text x={W - R} y={sy(threshold) + 9} textAnchor="end" fontSize="7.5" fill="#ff9d8b" fontFamily="IBM Plex Mono, monospace">
            {thresholdLabel || `threshold ${format(threshold)}`}
          </text>
        </>
      )}
      {breakX != null && (
        <>
          <line x1={sx(breakX)} x2={sx(breakX)} y1={T} y2={H - B} stroke="rgba(240,86,58,0.85)" strokeWidth="1.2" strokeDasharray="2 3" />
          <text
            x={Math.min(W - R, sx(breakX) + 5)}
            y={T + 8}
            textAnchor={sx(breakX) > W * 0.62 ? "end" : "start"}
            dx={sx(breakX) > W * 0.62 ? -4 : 0}
            fontSize="7.5"
            fill="#ffb3a3"
            fontFamily="IBM Plex Mono, monospace"
          >
            {breakLabel || `breaks at ×${breakX.toFixed(2)}`}
          </text>
        </>
      )}
      <path d={area} fill={`url(#${gid})`} />
      <path d={line} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      {my != null && (
        <>
          <line x1={sx(markerX)} x2={sx(markerX)} y1={T} y2={H - B} stroke="rgba(255,255,255,0.35)" strokeWidth="1" />
          <circle cx={sx(markerX)} cy={sy(my)} r="4.2" fill="#0b1220" stroke={markerColor || color} strokeWidth="2.2" />
        </>
      )}
      <text x={L} y={H - 6} fontSize="8" fill="#8b9cb5" fontFamily="IBM Plex Mono, monospace">
        {markerLabel || `×${x0.toFixed(2)}`}
      </text>
      <text x={W - R} y={H - 6} textAnchor="end" fontSize="8" fill="#8b9cb5" fontFamily="IBM Plex Mono, monospace">
        ×{x1.toFixed(2)}
      </text>
    </svg>
  );
}

/* ------------------------------------------------------------------ pieces */

function Lever({ name, spec, value, onChange }) {
  const id = `lab-lever-${name}`;
  const min = Number(spec.min);
  const max = Number(spec.max);
  const step = Number(spec.step) || 1;
  const pct = Math.max(0, Math.min(100, ((Number(value) - min) / (max - min || 1)) * 100));
  const changed = Math.abs(Number(value) - Number(spec.default)) > 1e-9;
  return (
    <div className="border-t border-white/10 pt-3 first:border-t-0 first:pt-0">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="flex items-center gap-1.5 text-[12.5px] font-semibold leading-tight text-ink">
          {changed && <span className="inline-block h-1.5 w-1.5 rounded-full bg-signal" aria-hidden="true" />}
          {spec.label}
        </label>
        <span className="shrink-0 whitespace-nowrap font-mono text-[11px] font-medium text-ink">
          {fmtLever(name, value)}
          <span className="ml-1 text-[9px] font-normal uppercase tracking-[0.08em] text-ink-mute">{unitNote(name)}</span>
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
        className="lever mt-1.5"
        style={{ "--pct": `${pct}%` }}
        aria-label={`${spec.label} (${spec.unit})`}
        aria-valuetext={`${fmtLever(name, value)} ${unitNote(name)}`}
      />
      <div className="flex justify-between font-mono text-[8.5px] text-ink-mute" aria-hidden="true">
        <span>{fmtLever(name, min)}</span>
        <span>forecast as issued: {fmtLever(name, spec.default)}</span>
        <span>{fmtLever(name, max)}</span>
      </div>
    </div>
  );
}

function Tile({ k, value, baseline }) {
  const t = TARGETS[k];
  const delta = baseline != null && Number.isFinite(Number(baseline)) ? Number(value) - Number(baseline) : null;
  return (
    <div className="rounded-[9px] border border-white/10 bg-white/[0.035] px-3 py-2.5">
      <p className="font-mono text-[8px] font-medium uppercase leading-snug tracking-[0.14em] text-ink-mute">{t.short}</p>
      <div className="mt-1.5 flex items-baseline gap-1.5">
        <span className="font-display text-[27px] font-semibold leading-none tracking-[-0.02em] text-ink">
          {fmtVal(k, value)}
        </span>
        <span className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">{t.unit}</span>
      </div>
      {delta != null && Math.abs(delta) >= (t.dec ? 0.05 : 0.5) && (
        <p className={`mt-1 font-mono text-[8.5px] ${delta > 0 ? "text-[#ffb3a3]" : "text-moss"}`}>
          {delta > 0 ? "+" : "−"}
          {Math.abs(delta).toFixed(t.dec)} vs forecast as issued
        </p>
      )}
    </div>
  );
}

function Loading({ label }) {
  return (
    <p className="flex items-center gap-2 font-mono text-[9.5px] uppercase tracking-[0.14em] text-ink-mute">
      <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-glacier" aria-hidden="true" />
      {label}
    </p>
  );
}

/* ------------------------------------------------------------------ app */

export default function App() {
  const [meta, setMeta] = useState(null);
  const [metaError, setMetaError] = useState(null);
  const [metaSeq, setMetaSeq] = useState(0);

  // ---- load model metadata (same backend as KangriNAV) ----------------------
  useEffect(() => {
    let cancelled = false;
    setMetaError(null);
    const load = async () => {
      try {
        const data = await getJson("/v1/meta");
        if (!cancelled) setMeta(data);
      } catch (e) {
        if (!cancelled) setMetaError(e.message || "Could not reach the KangriNAV API");
      }
    };
    load();
    return () => {
      cancelled = true;
    };
  }, [metaSeq]);

  const lab = meta?.storm_lab || null;
  const specs = lab?.param_specs || {};
  const features = useMemo(() => Object.keys(specs), [specs]);
  const defaults = useMemo(() => {
    const d = {};
    for (const k of features) d[k] = Number(specs[k]?.default ?? 0);
    return d;
  }, [features, specs]);

  const [params, setParams] = useState(null);
  const [presetId, setPresetId] = useState("issued");
  const active = useMemo(() => {
    const out = {};
    for (const k of features) out[k] = Number(params?.[k] ?? defaults[k] ?? 0);
    return out;
  }, [params, features, defaults]);
  const paramKey = features.map((k) => active[k]).join("|");
  const isBaseline = features.every((k) => Math.abs(active[k] - defaults[k]) < 1e-9);
  const activeRef = useRef(active);
  activeRef.current = active;

  const applyPreset = (p) => {
    const next = {};
    for (const k of features) {
      const v = p.params[k] ?? specs[k]?.default ?? 0;
      next[k] = clampToSpec(specs[k], v);
    }
    setParams(next);
    setPresetId(p.id);
  };
  const setLever = (k, v) => {
    setParams({ ...active, [k]: v });
    setPresetId(null);
  };

  // ---- live trace: prediction, model race, one-lever response curves -------
  const [trace, setTrace] = useState(null);
  const [traceState, setTraceState] = useState({ loading: false, error: null });
  useEffect(() => {
    if (!lab) return undefined;
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      setTraceState({ loading: true, error: null });
      try {
        const data = await postJson("/v1/outlook/trace", { storm_params: activeRef.current }, ctrl.signal);
        if (!data || data.available === false) throw new Error(data?.reason || "Model is not loaded");
        setTrace(data);
        setTraceState({ loading: false, error: null });
      } catch (e) {
        if (e.name === "AbortError") return;
        setTraceState({ loading: false, error: e.message || "Trace request failed" });
      }
    }, 250);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // paramKey captures every lever value.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab, paramKey]);

  // ---- valley outlook: the full road-network run is the headline (primary) ---
  // The surrogate trace above stays for the model race, curves and candidate
  // spread; /v1/outlook returns the full road-network run with the surrogate
  // beside it as a labelled comparison.
  const [outlook, setOutlook] = useState(null);
  const [outlookState, setOutlookState] = useState({ loading: false, error: null });
  const [baseOutlook, setBaseOutlook] = useState(null);
  useEffect(() => {
    if (!lab) return undefined;
    const ctrl = new AbortController();
    postJson("/v1/outlook", { storm_params: {} }, ctrl.signal)
      .then((data) => {
        if (data && data.available !== false) setBaseOutlook(data);
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [lab]);
  useEffect(() => {
    if (!lab) return undefined;
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      setOutlookState({ loading: true, error: null });
      try {
        const data = await postJson("/v1/outlook", { storm_params: { ...activeRef.current } }, ctrl.signal);
        if (!data || data.available === false) throw new Error(data?.reason || "Road-network outlook is not available");
        setOutlook(data);
        setOutlookState({ loading: false, error: null });
      } catch (e) {
        if (e.name === "AbortError") return;
        setOutlookState({ loading: false, error: e.message || "Outlook request failed" });
      }
    }, 200);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // paramKey captures every lever value.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab, paramKey]);

  // ---- breaking-point sweep: push precipitation across its whole range ------
  const sweepDeps = features.filter((k) => k !== SWEEP_LEVER).map((k) => active[k]).join("|");
  const [sweep, setSweep] = useState({ loading: false, error: null, points: null });
  useEffect(() => {
    if (!lab || !specs[SWEEP_LEVER]) return undefined;
    const ctrl = new AbortController();
    const spec = specs[SWEEP_LEVER];
    const timer = window.setTimeout(async () => {
      setSweep((s) => ({ ...s, loading: true, error: null }));
      const xs = Array.from({ length: SWEEP_POINTS }, (_, i) =>
        Math.round((Number(spec.min) + ((Number(spec.max) - Number(spec.min)) * i) / (SWEEP_POINTS - 1)) * 100) / 100
      );
      try {
        // 13 live full road-network runs (one per precipitation point). A
        // single failed point does not blank the chart; fewer than 5 do.
        const settled = await Promise.allSettled(
          xs.map(async (x) => {
            const r = await postJson("/v1/outlook", { storm_params: { ...activeRef.current, [SWEEP_LEVER]: x } }, ctrl.signal);
            if (!r || r.available === false) throw new Error(r?.reason || "Model is not loaded");
            return { x, ...r.prediction };
          })
        );
        if (ctrl.signal.aborted) return;
        const points = settled.filter((s) => s.status === "fulfilled").map((s) => s.value);
        if (points.length < 5) {
          const firstErr = settled.find((s) => s.status === "rejected")?.reason;
          throw new Error(firstErr?.message || "Sweep failed");
        }
        setSweep({ loading: false, error: null, points });
      } catch (e) {
        if (e.name === "AbortError" || ctrl.signal.aborted) return;
        setSweep({ loading: false, error: e.message || "Sweep failed", points: null });
      }
    }, 450);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // sweepDeps captures every lever except the swept one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab, sweepDeps]);

  const [sweepMetric, setSweepMetric] = useState("n_losing_access");
  const [curveMetric, setCurveMetric] = useState("loading_snow_cm");
  const [copied, setCopied] = useState(false);

  if (metaError) {
    return (
      <Shell core={meta?.contract}>
        <section className="sheet p-6">
          <p className="kicker text-signal">KangriLAB cannot reach the model</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">{metaError}</p>
          <button type="button" onClick={() => setMetaSeq((s) => s + 1)} className="btn mt-4 border-glacier bg-glacier text-[#04121e] hover:border-white hover:bg-white">
            Retry
          </button>
        </section>
      </Shell>
    );
  }
  if (!lab) {
    return (
      <Shell core={meta?.contract}>
        <section className="sheet p-6">
          <p className="kicker">KangriLAB</p>
          <p className="mt-2 text-[13px] leading-relaxed text-ink-soft">Waking the shared KangriNAV model…</p>
          <div className="mt-3 h-[2px] w-full overflow-hidden bg-white/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </section>
      </Shell>
    );
  }

  const pred = trace?.prediction || null;
  const baseline = trace?.baseline || null;
  const candidates = Array.isArray(trace?.candidates) ? trace.candidates : [];
  const boosted = candidates.find((c) => c.kind === "boosted_trees") || candidates.find((c) => c.selected) || null;
  const mlp = candidates.find((c) => c.kind === "mlp") || null;
  const candPreds = trace?.candidate_predictions || {};
  const boostedPred = boosted ? candPreds[boosted.name] : null;
  const mlpPred = mlp ? candPreds[mlp.name] : null;
  const curves = trace?.curves || {};
  const model = trace?.model || lab.surrogate || {};
  // Headline = full road-network run; trace stays the surrogate diagnostics.
  const outlookPred = outlook?.prediction || null;
  const basePred = baseOutlook?.prediction || null;
  const heroPred = outlookPred || pred;
  const outlookCmp = outlook?.comparison?.network_minus_surrogate || null;
  const outlookSurro = outlook?.surrogate?.prediction || null;

  const sweepSpec = specs[SWEEP_LEVER];
  const sweepPoints = sweep.points;
  const activeSweepMetric = SWEEP_METRICS.find((m) => m.key === sweepMetric) || SWEEP_METRICS[0];
  const accessBreak = sweepPoints ? crossing(sweepPoints, "n_losing_access", ACCESS_LIMIT) : null;
  const slowBreak = sweepPoints ? crossing(sweepPoints, "p90_effective_min", SLOW_LIMIT_MIN) : null;
  const headBreak = sweepPoints
    ? (accessBreak || slowBreak) && accessBreak && slowBreak
      ? accessBreak.x <= slowBreak.x ? accessBreak : slowBreak
      : accessBreak || slowBreak
    : null;
  const headBreakKind = headBreak && accessBreak && headBreak === accessBreak ? "access" : headBreak ? "slow" : null;

  // Link into the citizen app: opens KangriNAV with this predicted lying snow.
  const shareCm = heroPred ? Math.max(0, Math.min(100, Math.round(Number(heroPred.loading_snow_cm)))) : null;
  const navLink = `${NAV_URL}/?lat=${NAV_POINT.lat}&lng=${NAV_POINT.lng}&cm=${shareCm ?? ""}`;
  const copyNavLink = async () => {
    try {
      await navigator.clipboard.writeText(navLink);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      /* clipboard blocked: the link is still visible on screen */
    }
  };

  const fmtSweep = (v) => (sweepMetric === "n_losing_access" ? `${Math.round(v)}` : Number(v).toFixed(1));

  return (
    <Shell core={meta?.contract}>
      {/* ------------------------------- hero ------------------------------- */}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)] lg:items-stretch">
        <section className="sheet relative flex flex-col overflow-hidden px-5 pb-5 pt-6 sm:px-6" data-lab-hero>
          <span className="pointer-events-none absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r from-violet via-glacier to-signal" aria-hidden="true" />
          <span className="pointer-events-none absolute -right-16 -top-20 h-52 w-52 rounded-full bg-violet/25 blur-3xl" aria-hidden="true" />
          <div className="relative flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="flex items-center gap-1.5 font-mono text-[8.5px] font-medium uppercase tracking-[0.18em] text-[#c4b5fd]">
                <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-violet shadow-[0_0_8px_rgba(167,139,250,0.9)]" aria-hidden="true" />
                Live full road-network run · fresh snow in the heaviest 24 h
              </p>
              <div className="mt-2 flex items-end gap-2.5">
                <span className="hero-num font-display text-[72px] font-semibold leading-[0.82] tracking-[-0.035em] sm:text-[86px]">
                  {heroPred ? fmtVal("loading_snow_cm", heroPred.loading_snow_cm) : "…"}
                </span>
                <span className="mb-2 font-mono text-[12px] font-medium uppercase tracking-[0.2em] text-ink-mute">cm</span>
              </div>
            </div>
            <div className="text-right">
              <p className="font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.12em] text-ink-soft">
                full road-network run{outlookPred?.n_settlements != null ? ` · ${outlookPred.n_settlements} settlements` : ""}
                {outlookPred?.n_facilities != null ? ` · ${outlookPred.n_facilities} facilities` : ""}
                <br />
                surrogate emulator: {model.family || lab.surrogate?.family} · {model.n_samples ?? lab.surrogate?.n_samples} runs ·
                held-out R² {model.mean_heldout_r2 != null ? Number(model.mean_heldout_r2).toFixed(3) : "—"}
              </p>
              <span className={`mt-2 inline-block rounded-full border px-2 py-0.5 font-mono text-[8px] font-semibold uppercase tracking-[0.14em] ${isBaseline ? "border-moss/50 text-moss" : "border-glacier/60 text-[#9ed9ff]"}`}>
                {isBaseline ? "Forecast as issued" : "Storm modified"}
              </span>
            </div>
          </div>
          <p className="relative mt-3 max-w-[52ch] text-[11.5px] leading-relaxed text-ink-soft">
            One shared engine behind both apps. The headline figures come from the full road-network model:
            the bundled forecast baseline at Gulmarg town (the Open-Meteo snapshot the model was fitted
            to, not the live weather) moved by the levers below, then Dijkstra from every mapped
            clinic and hospital over the drivable road graph to all 52 mapped settlements. A gradient-boosted
            emulator (fitted to 131 full-network runs) is reported beside it as a comparison and drives the
            live trace, response curves and stress bench. Not a weather forecast. Design one storm here, then
            push it through the research stress-test bench below: thousands of scenarios, sensitivity, tail
            fits, reliability and fragility, the way a forecasting desk stress-tests a warning system.
          </p>
          <div className="relative mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {TILES.map((k) => (
              <Tile key={k} k={k} value={heroPred?.[k]} baseline={basePred?.[k] ?? baseline?.[k]} />
            ))}
          </div>
          {outlookState.loading && (
            <p className="relative mt-3 font-mono text-[8.5px] uppercase tracking-[0.12em] text-glacier" data-outlook-running>
              Running the full road network…
            </p>
          )}
          {outlookState.error && !outlookPred && (
            <p className="relative mt-3 text-[11px] text-[#ffb3a3]">
              Road-network outlook did not return: {outlookState.error}. Showing the surrogate trace instead.
            </p>
          )}
          {outlook?.fallback?.used && (
            <p className="relative mt-3 rounded-[8px] border border-[#fbbf24]/45 bg-[#fbbf24]/[0.07] px-3 py-2 text-[10.5px] leading-relaxed text-[#fde9b8]" data-outlook-fallback>
              {outlook.fallback.label}
            </p>
          )}
          {outlookSurro && !outlook?.fallback?.used && (
            <p className="relative mt-3 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-mute" data-surrogate-compare>
              surrogate emulator at the same levers: {fmtVal("loading_snow_cm", outlookSurro.loading_snow_cm)} cm fresh snow ·{" "}
              {fmtVal("n_losing_access", outlookSurro.n_losing_access)} of 52 losing access — comparison only; it drives the
              trace, curves and stress bench below
              {outlookCmp?.n_losing_access != null
                ? ` (differs from the road-network run by ${Number(outlookCmp.n_losing_access) > 0 ? "+" : ""}${Number(outlookCmp.n_losing_access).toFixed(1)} settlements)`
                : ""}
            </p>
          )}
        </section>

        <section className="sheet px-5 pb-5 pt-5 sm:px-6">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <p className="kicker text-[#c4b5fd]">Storm levers</p>
              <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">Design the storm</h2>
            </div>
            {traceState.loading && <Loading label="Scoring" />}
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => applyPreset(p)}
                title={p.note}
                className={`rounded-full border px-2.5 py-1 font-mono text-[9px] font-medium uppercase tracking-[0.08em] transition ${
                  presetId === p.id
                    ? "border-glacier bg-glacier/20 text-white"
                    : "border-white/12 text-ink-soft hover:border-white/35 hover:text-white"
                }`}
              >
                {p.name}
              </button>
            ))}
          </div>
          <div className="mt-4 flex flex-col gap-3">
            {features.map((k) => (
              <Lever key={k} name={k} spec={specs[k]} value={active[k]} onChange={(v) => setLever(k, v)} />
            ))}
          </div>
          {traceState.error && <p className="mt-3 text-[11px] text-[#ffb3a3]">{traceState.error}</p>}
        </section>
      </div>

      {/* -------------------------- breaking point -------------------------- */}
      <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-break-point>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="kicker text-signal">Breaking point · single-lever sweep</p>
            <h2 className="mt-1 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-white">
              How much storm until the valley breaks?
            </h2>
          </div>
          <span className="rounded-full border border-white/15 px-2.5 py-1 font-mono text-[8px] font-medium uppercase tracking-[0.12em] text-ink-soft">
            {SWEEP_POINTS} live full road-network runs along precipitation
          </span>
        </div>
        <p className="mt-2 max-w-[82ch] text-[12px] leading-relaxed text-ink-soft">
          The precipitation lever is swept from {fmtLever(SWEEP_LEVER, sweepSpec.min)} to{" "}
          {fmtLever(SWEEP_LEVER, sweepSpec.max)} with your other levers held where they are. Each point is a real
          call to the same engine — the full road-network run, not the emulator — and only the crossing between two
          points is interpolated. Breaking point = first time half the mapped valley ({ACCESS_LIMIT} of the 52
          mapped settlements) loses vehicle access, or the slowest tenth of journeys passes 2 hours. For the full
          stress test — many levers moving at once, with probabilities attached — see the research bench below
          (that bench samples the fitted surrogate).
        </p>

        <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-center">
          <div>
            {sweep.error && <p className="text-[12px] text-[#ffb3a3]">{sweep.error}</p>}
            {!sweepPoints && !sweep.error && <Loading label="Sweeping precipitation…" />}
            {sweepPoints && (
              <>
                <div className="flex items-end gap-3">
                  {headBreak ? (
                    <>
                      <span className={`font-display text-[58px] font-semibold leading-[0.85] tracking-[-0.03em] ${headBreak.already ? "hero-num-signal" : "hero-num"}`}>
                        ×{headBreak.x.toFixed(2)}
                      </span>
                      <span className="mb-1.5 max-w-[22ch] font-mono text-[9.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-soft">
                        {headBreak.already ? "already past the line at the lowest setting" : headBreakKind === "access" ? "precipitation at which the valley loses vehicle access" : "precipitation at which the slowest tenth passes 2 h"}
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="hero-num font-display text-[46px] font-semibold leading-[0.85] tracking-[-0.03em]">SAFE</span>
                      <span className="mb-1.5 max-w-[24ch] font-mono text-[9.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-soft">
                        neither line is crossed inside the trained range
                      </span>
                    </>
                  )}
                </div>
                <dl className="mt-4 grid gap-2 sm:grid-cols-2">
                  <div className="rounded-[9px] border border-white/10 bg-white/[0.035] px-3 py-2.5">
                    <dt className="font-mono text-[8px] uppercase tracking-[0.14em] text-ink-mute">Access breaks · {ACCESS_LIMIT} of 52 lose vehicles</dt>
                    <dd className="mt-1 font-display text-[22px] font-semibold text-ink">
                      {accessBreak ? `${accessBreak.already ? "≤ " : ""}×${accessBreak.x.toFixed(2)}` : "not in range"}
                    </dd>
                  </div>
                  <div className="rounded-[9px] border border-white/10 bg-white/[0.035] px-3 py-2.5">
                    <dt className="font-mono text-[8px] uppercase tracking-[0.14em] text-ink-mute">Slowest tenth passes 2 h</dt>
                    <dd className="mt-1 font-display text-[22px] font-semibold text-ink">
                      {slowBreak ? `${slowBreak.already ? "≤ " : ""}×${slowBreak.x.toFixed(2)}` : "not in range"}
                    </dd>
                  </div>
                </dl>
              </>
            )}
          </div>

          <div className="rounded-[10px] border border-white/10 bg-[#0a1220]/70 px-3 pb-2 pt-3">
            <div className="flex flex-wrap gap-1.5">
              {SWEEP_METRICS.map((m) => (
                <button
                  key={m.key}
                  type="button"
                  onClick={() => setSweepMetric(m.key)}
                  className={`rounded-full border px-2.5 py-1 font-mono text-[8.5px] font-medium uppercase tracking-[0.08em] transition ${
                    sweepMetric === m.key
                      ? "border-glacier bg-glacier/20 text-white"
                      : "border-white/12 text-ink-mute hover:border-white/35 hover:text-white"
                  }`}
                >
                  {TARGETS[m.key].short}
                </button>
              ))}
            </div>
            {sweepPoints ? (
              <Chart
                xs={sweepPoints.map((p) => p.x)}
                ys={sweepPoints.map((p) => Number(p[activeSweepMetric.key]) || 0)}
                color={TARGETS[activeSweepMetric.key].color}
                format={fmtSweep}
                markerX={active[SWEEP_LEVER]}
                markerColor="#ffffff"
                markerLabel={`you · ${fmtLever(SWEEP_LEVER, active[SWEEP_LEVER])}`}
                threshold={activeSweepMetric.threshold}
                thresholdLabel={activeSweepMetric.thresholdLabel}
                breakX={
                  activeSweepMetric.key === "n_losing_access" && accessBreak && !accessBreak.already
                    ? accessBreak.x
                    : activeSweepMetric.key === "p90_effective_min" && slowBreak && !slowBreak.already
                      ? slowBreak.x
                      : null
                }
                breakLabel={
                  activeSweepMetric.key === "n_losing_access" && accessBreak
                    ? `breaks ×${accessBreak.x.toFixed(2)}`
                    : `2 h at ×${slowBreak ? slowBreak.x.toFixed(2) : "—"}`
                }
                ariaLabel={`${activeSweepMetric.label} against precipitation multiplier`}
              />
            ) : (
              <div className="mt-3 h-[128px] animate-pulse rounded-md bg-white/[0.03]" aria-hidden="true" />
            )}
            <p className="pb-1 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
              Sweep on precipitation ×{sweepSpec.min.toFixed(2)}–×{sweepSpec.max.toFixed(2)} · other levers held fixed
            </p>
          </div>
        </div>
      </section>

      {/* ------------------- valley maps: the outlook, drawn ------------------ */}
      <ValleyMaps outlook={outlook} baseOutlook={baseOutlook} loading={outlookState.loading} />

      {/* ------------------------ research stress bench ---------------------- */}
      <StressBench lab={lab} specs={specs} features={features} active={active} />

      {/* ----------- Kangri Core: geographic outcomes, scenarios, evaluation ---------- */}
      <CoreBench active={active} features={features} defaults={defaults} />

      {/* ----------------------------- model race ---------------------------- */}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-start">
        <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-model-race>
          <p className="kicker text-glacier">Model race</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            Two candidates, same levers
          </h2>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            Both were fitted on the same {lab.surrogate?.n_samples ?? "—"} full road-network runs. The boosted trees
            stay as the selected surrogate because they scored higher on held-out runs — the valley outlook above is
            the full road-network run itself. The neural network is kept as a live comparison, never as the surrogate.
          </p>
          <div className="mt-4 grid gap-2.5 sm:grid-cols-2">
            {[boosted, mlp].filter(Boolean).map((c) => {
              const isTrees = c.kind === "boosted_trees";
              const p = isTrees ? boostedPred : mlpPred;
              return (
                <div
                  key={c.name}
                  className={`rounded-[10px] border px-3.5 py-3 ${
                    c.selected ? "border-glacier/50 bg-glacier/[0.08]" : "border-white/12 bg-white/[0.03]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-ink-soft">
                      {isTrees ? "Boosted trees" : "Neural network · MLP"}
                    </p>
                    <span className={`rounded-full border px-1.5 py-0.5 font-mono text-[7.5px] font-semibold uppercase tracking-[0.1em] ${c.selected ? "border-glacier/60 text-[#9ed9ff]" : "border-white/15 text-ink-mute"}`}>
                      {c.selected ? "selected surrogate" : "comparison"}
                    </span>
                  </div>
                  <p className="mt-2 font-display text-[16px] font-semibold leading-snug text-white">{c.name}</p>
                  <div className="mt-1 flex items-baseline gap-1.5">
                    <span className="font-display text-[38px] font-semibold leading-none tracking-[-0.02em] text-ink">
                      {p ? fmtVal("loading_snow_cm", p.loading_snow_cm) : "…"}
                    </span>
                    <span className="font-mono text-[9px] uppercase tracking-[0.12em] text-ink-mute">cm fresh snow</span>
                  </div>
                  <dl className="mt-3 space-y-1 font-mono text-[9px] text-ink-soft">
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-mute">held-out mean R²</dt>
                      <dd>{c.mean_heldout_r2 != null ? Number(c.mean_heldout_r2).toFixed(3) : "—"}</dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-mute">losing vehicle access</dt>
                      <dd>{p ? `${fmtVal("n_losing_access", p.n_losing_access)} of 52` : "—"}</dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-mute">slowest tenth</dt>
                      <dd>{p ? `${fmtVal("p90_effective_min", p.p90_effective_min)} min` : "—"}</dd>
                    </div>
                  </dl>
                </div>
              );
            })}
          </div>
          {boostedPred && mlpPred && (
            <p className="mt-3 rounded-[8px] border border-white/10 bg-white/[0.03] px-3 py-2 font-mono text-[9px] leading-relaxed text-ink-soft">
              On these levers the two disagree by{" "}
              <span className="text-white">
                {Math.abs(Number(boostedPred.loading_snow_cm) - Number(mlpPred.loading_snow_cm)).toFixed(1)} cm
              </span>{" "}
              of fresh snow and{" "}
              <span className="text-white">
                {Math.abs(Number(boostedPred.n_losing_access) - Number(mlpPred.n_losing_access)).toFixed(1)}
              </span>{" "}
              settlements losing access. The gap is model-form uncertainty (candidate disagreement), not a weather
              confidence interval.
            </p>
          )}
        </section>

        {/* ------------------------ response curves ------------------------ */}
        <section className="sheet px-5 pb-5 pt-5 sm:px-6">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <p className="kicker text-[#c4b3fd]">Response curves</p>
              <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
                One lever at a time
              </h2>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {CURVE_METRICS.map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setCurveMetric(k)}
                  className={`rounded-full border px-2.5 py-1 font-mono text-[8.5px] font-medium uppercase tracking-[0.08em] transition ${
                    curveMetric === k
                      ? "border-glacier bg-glacier/20 text-white"
                      : "border-white/12 text-ink-mute hover:border-white/35 hover:text-white"
                  }`}
                >
                  {TARGETS[k].short}
                </button>
              ))}
            </div>
          </div>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            Each curve moves one lever across its trained range with the rest held at your current setting
            (dot = you). Flat stretches mean the model sees no further change there.
          </p>
          <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
            {features.map((k) => {
              const c = curves[k];
              const ys = c?.y?.[curveMetric];
              if (!Array.isArray(c?.x) || !Array.isArray(ys)) return null;
              return (
                <div key={k} className="rounded-[9px] border border-white/10 bg-[#0a1220]/70 px-2.5 pb-1 pt-2" data-curve={k}>
                  <p className="flex items-baseline justify-between gap-2 font-mono text-[8.5px] font-semibold uppercase tracking-[0.1em] text-ink-soft">
                    <span>{specs[k].label}</span>
                    <span className="text-ink-mute">
                      {fmtVal(curveMetric, interpolate(c.x, ys, active[k]))} {TARGETS[curveMetric].unit}
                    </span>
                  </p>
                  <Chart
                    xs={c.x}
                    ys={ys}
                    color={TARGETS[curveMetric].color}
                    format={(v) => fmtVal(curveMetric, v)}
                    markerX={active[k]}
                    markerLabel={fmtLever(k, active[k])}
                    ariaLabel={`${TARGETS[curveMetric].label} response to ${specs[k].label}`}
                  />
                </div>
              );
            })}
          </div>
        </section>
      </div>

      {/* --------------------------- hand-off link --------------------------- */}
      <section className="sheet relative overflow-hidden px-5 pb-5 pt-5 sm:px-6">
        <span className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-glacier to-transparent" aria-hidden="true" />
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
          <div className="max-w-[58ch]">
            <p className="kicker text-glacier">Hand-off to KangriNAV</p>
            <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
              Take this storm to the citizen app
            </h2>
            <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
              Opens KangriNAV at {NAV_POINT.label} with{" "}
              <strong className="font-semibold text-ink">{shareCm != null ? `${shareCm} cm` : "…"}</strong> of lying
              snow — this storm&apos;s fresh-snow figure from the same full road-network run — so the road graph can
              route the nearest care and show the delay along the way. It is read as a shared-lab depth there, not the
              forecast.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={navLink}
              data-lab-link
              className="btn border-glacier bg-glacier text-[#04121e] hover:border-white hover:bg-white"
            >
              Open in KangriNAV →
            </a>
            <button type="button" onClick={copyNavLink} className="btn border-white/20 text-ink-soft hover:border-white/50 hover:text-white">
              {copied ? "Link copied" : "Copy link"}
            </button>
          </div>
        </div>
      </section>
    </Shell>
  );
}

/* ------------------------------------------------------------------ shell */

function Shell({ children, core }) {
  return (
    <div className="lab-bg relative min-h-screen overflow-x-hidden font-sans text-ink">
      <div className="lab-grid pointer-events-none absolute inset-x-0 top-0 h-[420px]" aria-hidden="true" />
      <header className="relative z-10 mx-auto flex w-full max-w-[1240px] flex-wrap items-center justify-between gap-3 px-4 pb-2 pt-5 sm:px-6">
        <a href="/" className="flex min-w-0 items-center gap-2.5" aria-label="KangriLAB home">
          <span className="violet-mark flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px]" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
              <path d="M8.5 3.5h7M9.5 3.5v5.2L5.2 17a2.4 2.4 0 0 0 2.1 3.5h9.4a2.4 2.4 0 0 0 2.1-3.5l-4.3-8.3V3.5" stroke="#fff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M7.6 15.2h8.8" stroke="#fff" strokeWidth="1.7" strokeLinecap="round" />
            </svg>
          </span>
          <span className="flex min-w-0 flex-col items-start">
            <span className="font-display text-[18px] font-semibold leading-none tracking-[0.04em] text-white">
              Kangri<span className="bg-gradient-to-r from-[#c4b5fd] to-[#a78bfa] bg-clip-text text-transparent">LAB</span>
            </span>
            <span className="mt-1 font-mono text-[7.5px] font-medium uppercase leading-none tracking-[0.16em] text-[#8b9cb5]">
              Research interface · Gulmarg · one shared engine, Kangri Core
            </span>
          </span>
        </a>
        <nav className="flex flex-wrap items-center gap-2" aria-label="KangriLAB links">
          <span className="hidden rounded-full border border-white/12 px-2.5 py-1 font-mono text-[8px] font-medium uppercase tracking-[0.12em] text-ink-mute sm:inline">
            Simulation only · not a weather forecast
          </span>
          <a
            href={TWIN_URL}
            target="_blank"
            rel="noreferrer"
            data-lab-twin-link
            className="btn border-violet/50 text-[#c4b5fd] hover:border-violet hover:bg-violet hover:text-[#140a2e]"
          >
            Digital twin ↗
          </a>
          <a
            href={NAV_URL}
            target="_blank"
            rel="noreferrer"
            data-lab-nav-link
            className="btn border-glacier/50 text-[#9ed9ff] hover:border-glacier hover:bg-glacier hover:text-[#04121e]"
          >
            KangriNAV app ↗
          </a>
        </nav>
      </header>
      <main className="relative z-10 mx-auto flex w-full max-w-[1240px] flex-col gap-4 px-4 pb-10 pt-2 sm:px-6">{children}</main>
      <footer className="relative z-10 mx-auto w-full max-w-[1240px] px-4 pb-8 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-[#5d6f89] sm:px-6">
        Simulation only · valley outlook from the full road-network run (surrogate shown beside it as a comparison)
        on the bundled Open-Meteo forecast baseline (the snapshot the model was fitted to, not the live weather) ·
        trace, curves and stress-bench statistics are computed on the fitted surrogate over its design box, not
        weather or climate probabilities · forecast (model output), not an observation · not operational advice ·
        KangriLAB and KangriNAV share one API (Kangri Core)
        {core ? (
          <>
            <br />
            Kangri Core {core.core_version} · model {core.model_version} · artifact built{" "}
            {String(core.artifact_generated_at_utc || "").replace("T", " ").replace("+00:00", " UTC")}
          </>
        ) : null}
      </footer>
    </div>
  );
}
