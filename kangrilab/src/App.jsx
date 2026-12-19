import { useEffect, useMemo, useRef, useState } from "react";
import { getJson, postJson } from "./api.js";
import TwinPanel from "./TwinPanel.jsx";
import StressBench from "./StressBench.jsx";
import CoreBench from "./CoreBench.jsx";
import ValleyMaps from "./ValleyMaps.jsx";

/** The citizen app this lab feeds. A shared scenario link opens it on the map. */
const NAV_URL = "https://kangrinav.vercel.app";
/** The map-first KangriNAV dashboard: the same engine and forecast, as a live twin. */
const TWIN_URL = "https://kangrinav-twin.vercel.app";
/** Address framed in the storm page; the local twin when developing. */
const TWIN_PANEL_URL = /^(localhost|127\.0\.0\.1)$/.test(window.location.hostname) ? `http://${window.location.hostname}:5173` : TWIN_URL;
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
  loading_snow_cm: { label: "Fresh snow · heaviest 24 h", short: "Fresh snow", unit: "cm", dec: 1, color: "#56c4dc" },
  valley_snow_cm: { label: "Snow at the valley floor", short: "Valley snow", unit: "cm", dec: 1, color: "#9bdcea" },
  valley_rain_mm: { label: "Rain at the valley floor", short: "Valley rain", unit: "mm", dec: 1, color: "#6bbf9f" },
  median_effective_min: { label: "Median journey to care", short: "Median to care", unit: "min", dec: 1, color: "#e9ae45" },
  p90_effective_min: { label: "Slowest tenth, journey to care", short: "Slowest 10%", unit: "min", dec: 1, color: "#e28a3c" },
  n_over_2h: { label: "Settlements over 2 h from care", short: "Over 2 h", unit: "of 52", dec: 0, color: "#e5534b" },
  n_losing_access: { label: "Settlements losing vehicle access", short: "Losing access", unit: "of 52", dec: 0, color: "#e5534b" },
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
          <text x={W - R} y={sy(threshold) + 9} textAnchor="end" fontSize="7.5" fill="#f2a49d" fontFamily="IBM Plex Mono, monospace">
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
          <circle cx={sx(markerX)} cy={sy(my)} r="4.2" fill="#0a1626" stroke={markerColor || color} strokeWidth="2.2" />
        </>
      )}
      <text x={L} y={H - 6} fontSize="8" fill="#8a9db3" fontFamily="IBM Plex Mono, monospace">
        {markerLabel || `×${x0.toFixed(2)}`}
      </text>
      <text x={W - R} y={H - 6} textAnchor="end" fontSize="8" fill="#8a9db3" fontFamily="IBM Plex Mono, monospace">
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
        <label htmlFor={id} className="flex items-center gap-1.5 text-[13px] font-semibold leading-tight text-ink">
          {changed && <span className="inline-block h-1.5 w-1.5 rounded-full bg-signal" aria-hidden="true" />}
          {spec.label}
        </label>
        <span className="shrink-0 whitespace-nowrap text-[12px] font-medium text-ink">
          {fmtLever(name, value)}
          <span className="ml-1 text-[11px] font-normal text-ink-mute">{unitNote(name)}</span>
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
      <div className="flex justify-between text-[11px] text-ink-mute" aria-hidden="true">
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
  const moved = delta != null && Math.abs(delta) >= (t.dec ? 0.05 : 0.5);
  return (
    <div>
      <dt className="text-[13px] text-ink-mute">{t.short}</dt>
      <dd className="mt-0.5 whitespace-nowrap text-[20px] font-semibold leading-tight text-white">
        {fmtVal(k, value)} <span className="text-[13px] font-normal text-ink-soft">{t.unit}</span>
      </dd>
      <dd className={`text-[12px] ${moved ? (delta > 0 ? "text-[#ffb3a3]" : "text-moss") : "text-ink-mute"}`} title="Compared with the forecast as issued">
        {moved ? `${delta > 0 ? "+" : "−"}${Math.abs(delta).toFixed(t.dec)}` : "no change"}
      </dd>
    </div>
  );
}

function Loading({ label }) {
  return (
    <p className="flex items-center gap-2 text-[11.5px] text-ink-mute">
      <span className="inline-block h-1.5 w-1.5 rounded-full bg-glacier" aria-hidden="true" />
      {label}
    </p>
  );
}

/* ------------------------------------------------------------------ app */

export default function App() {
  const [tab, setTab] = useState(tabFromHash);
  // Heavy sections mount on first visit and keep their results afterwards.
  const [seen, setSeen] = useState(() => ({ [tabFromHash()]: true }));
  useEffect(() => {
    const sync = () => {
      const id = tabFromHash();
      setTab(id);
      setSeen((s) => ({ ...s, [id]: true }));
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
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
    // Drop the old curve at once: it belongs to the previous storm.
    setSweep({ loading: true, error: null, points: null });
    const timer = window.setTimeout(async () => {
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
          <p className="kicker">KangriLAB cannot reach the model</p>
          <p className="mt-2 text-[13.5px] leading-relaxed text-ink-soft">{metaError}</p>
          <button type="button" onClick={() => setMetaSeq((s) => s + 1)} className="btn mt-4 border-glacier bg-glacier text-[#07111f] hover:border-white hover:bg-white">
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
          <p className="mt-2 text-[13.5px] leading-relaxed text-ink-soft">Waking the shared KangriNAV model…</p>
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
    <Shell core={meta?.contract} tab={tab}>
      {tab !== "storm" && (
        <StormStrip
          pred={heroPred}
          loading={outlookState.loading}
          name={PRESETS.find((x) => x.id === presetId)?.name || (isBaseline ? "Forecast as issued" : "Your storm")}
        />
      )}
      <div className={tab === "storm" ? "flex flex-col gap-4" : "hidden"}>
      {/* ------------------- levers, results and the twin ------------------- */}
      <div className="grid gap-4 lg:min-h-[calc(100svh-88px)] lg:grid-cols-[360px_minmax(0,1fr)] xl:grid-cols-[400px_minmax(0,1fr)]">
        <section className="sheet px-5 pb-5 pt-5">
          <div className="flex items-baseline justify-between gap-2">
            <h1 className="font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">Design the storm</h1>
            {outlookState.loading && <span className="text-[13px] text-glacier" data-outlook-running>Running…</span>}
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => applyPreset(p)}
                title={p.note}
                className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                  presetId === p.id
                    ? "border-glacier bg-glacier/20 text-white"
                    : "border-ink-line text-ink-soft hover:border-white/35 hover:text-white"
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
          {traceState.error && <p className="mt-3 text-[12px] text-[#ffb3a3]">{traceState.error}</p>}
          <details className="mt-4 border-t border-white/10 pt-3 text-[13px] leading-relaxed text-ink-soft">
            <summary className="cursor-pointer font-medium text-ink hover:text-white">How this is calculated</summary>
            <p className="mt-2">
              Each change runs the full road network again: every mapped clinic and hospital to all 52 mapped
              settlements. The baseline is a fixed Open-Meteo snapshot, not the live weather.
            </p>
            <p className="mt-2">
              The map treats the storm&apos;s fresh snow as lying snow. It moves the current forecast&apos;s snowline by
              the temperature lever at 6.5 °C per km, which is an estimate. Snow shading fades out where the elevation data ends.
            </p>
            <p className="mt-2">
              A faster model ({model.family || lab.surrogate?.family}, {model.n_samples ?? lab.surrogate?.n_samples} runs,
              held-out R² {model.mean_heldout_r2 != null ? Number(model.mean_heldout_r2).toFixed(3) : "—"}) drives the curves and stress tests only.
              {outlookSurro && !outlook?.fallback?.used && (
                <span data-surrogate-compare>
                  {" "}For this storm it gives {fmtVal("loading_snow_cm", outlookSurro.loading_snow_cm)} cm of fresh snow and{" "}
                  {fmtVal("n_losing_access", outlookSurro.n_losing_access)} of 52 losing access.
                </span>
              )}
            </p>
          </details>
        </section>

        <div className="flex min-w-0 flex-col gap-4">
          <section className="sheet px-5 py-4" data-lab-hero>
            <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
              <div>
                <p className="text-[13px] text-ink-soft">Fresh snow in the heaviest 24 hours</p>
                <p className="mt-1 flex items-baseline gap-2">
                  <span className="hero-num font-display text-[46px] font-semibold leading-none tracking-[-0.03em]">
                    {heroPred ? fmtVal("loading_snow_cm", heroPred.loading_snow_cm) : "…"}
                  </span>
                  <span className="text-[14px] text-ink-soft">cm</span>
                </p>
              </div>
              <dl className="grid w-full grid-cols-2 items-end gap-x-5 gap-y-3 sm:w-auto sm:min-w-[300px] sm:flex-1 sm:grid-cols-3 xl:grid-cols-6">
                {TILES.map((k) => (
                  <Tile key={k} k={k} value={heroPred?.[k]} baseline={basePred?.[k] ?? baseline?.[k]} />
                ))}
              </dl>
            </div>
          {outlookState.error && !outlookPred && (
            <p className="relative mt-3 text-[12px] text-[#ffb3a3]">
              Road-network outlook did not return: {outlookState.error}. Showing the surrogate trace instead.
            </p>
          )}
          {outlook?.fallback?.used && (
            <p className="relative mt-3 rounded-md border border-[#e9ae45]/45 bg-[#e9ae45]/[0.07] px-3 py-2 text-[12px] leading-relaxed text-[#fde9b8]" data-outlook-fallback>
              {outlook.fallback.label}
            </p>
          )}
          </section>
          <TwinPanel
            url={TWIN_PANEL_URL}
            start={NAV_POINT}
            cm={shareCm}
            temperatureOffset={active.temperature_offset_c}
            settlements={outlook?.settlement_places}
            running={outlookState.loading}
          />
        </div>
      </div>

      {/* -------------------------- breaking point -------------------------- */}
      <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-break-point>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="kicker">Breaking point</p>
            <h2 className="mt-1 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-white">
              How much storm until the valley breaks?
            </h2>
          </div>
          <span className="rounded-md border border-white/15 px-2.5 py-1 text-[11px] font-medium text-ink-soft">
            {SWEEP_POINTS} live full road-network runs along precipitation
          </span>
        </div>
        <p className="mt-2 max-w-[82ch] text-[13px] leading-relaxed text-ink-soft">
          The precipitation lever is swept from {fmtLever(SWEEP_LEVER, sweepSpec.min)} to{" "}
          {fmtLever(SWEEP_LEVER, sweepSpec.max)} with your other levers held where they are. Each point is a real
          call to the same engine (the full road-network run, not the emulator) and only the crossing between two
          points is interpolated. Breaking point = first time half the mapped valley ({ACCESS_LIMIT} of the 52
          mapped settlements) loses vehicle access, or the slowest tenth of journeys passes 2 hours. For the full
          stress test (many levers moving at once, with probabilities attached) see Stress tests
          (they sample the fitted surrogate).
        </p>

        <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-center">
          <div>
            {sweep.error && <p className="text-[13px] text-[#ffb3a3]">{sweep.error}</p>}
            {!sweepPoints && !sweep.error && <Loading label="Sweeping precipitation…" />}
            {sweepPoints && (
              <>
                <div className="flex items-end gap-3">
                  {headBreak ? (
                    <>
                      <span className={`font-display text-[58px] font-semibold leading-[0.85] tracking-[-0.03em] ${headBreak.already ? "hero-num-signal" : "hero-num"}`}>
                        ×{headBreak.x.toFixed(2)}
                      </span>
                      <span className="mb-1.5 max-w-[22ch] text-[11.5px] leading-relaxed text-ink-soft">
                        {headBreak.already ? "already past the line at the lowest setting" : headBreakKind === "access" ? "precipitation at which the valley loses vehicle access" : "precipitation at which the slowest tenth passes 2 h"}
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="hero-num font-display text-[46px] font-semibold leading-[0.85] tracking-[-0.03em]">None</span>
                      <span className="mb-1.5 max-w-[24ch] text-[11.5px] leading-relaxed text-ink-soft">
                        neither line is crossed inside the trained range
                      </span>
                    </>
                  )}
                </div>
                <dl className="mt-4 grid gap-2 sm:grid-cols-2">
                  <div className="rounded-md border border-white/10 bg-white/[0.035] px-3 py-2.5">
                    <dt className="text-[11px] text-ink-mute">Access breaks · {ACCESS_LIMIT} of 52 lose vehicles</dt>
                    <dd className="mt-1 font-display text-[22px] font-semibold text-ink">
                      {accessBreak ? `${accessBreak.already ? "≤ " : ""}×${accessBreak.x.toFixed(2)}` : "not in range"}
                    </dd>
                  </div>
                  <div className="rounded-md border border-white/10 bg-white/[0.035] px-3 py-2.5">
                    <dt className="text-[11px] text-ink-mute">Slowest tenth passes 2 h</dt>
                    <dd className="mt-1 font-display text-[22px] font-semibold text-ink">
                      {slowBreak ? `${slowBreak.already ? "≤ " : ""}×${slowBreak.x.toFixed(2)}` : "not in range"}
                    </dd>
                  </div>
                </dl>
              </>
            )}
          </div>

          <div className="rounded-md border border-white/10 bg-[#0a1626]/70 px-3 pb-2 pt-3">
            <div className="flex flex-wrap gap-1.5">
              {SWEEP_METRICS.map((m) => (
                <button
                  key={m.key}
                  type="button"
                  onClick={() => setSweepMetric(m.key)}
                  className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                    sweepMetric === m.key
                      ? "border-glacier bg-glacier/20 text-white"
                      : "border-ink-line text-ink-mute hover:border-white/35 hover:text-white"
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
            <p className="pb-1 text-[11px] text-ink-mute">
              Sweep on precipitation ×{sweepSpec.min.toFixed(2)}–×{sweepSpec.max.toFixed(2)} · other levers held fixed
            </p>
          </div>
        </div>
      </section>

      </div>

      {/* ------------------- valley maps: the outlook, drawn ------------------ */}
      {tab === "valley" && <ValleyMaps outlook={outlook} baseOutlook={baseOutlook} loading={outlookState.loading} />}

      {/* ------------------------ research stress bench ---------------------- */}
      {seen.stress && (
        <div className={tab === "stress" ? "flex flex-col gap-4" : "hidden"}>
          <StressBench lab={lab} specs={specs} features={features} active={active} />
        </div>
      )}

      {/* ----------- Kangri Core: geographic outcomes, scenarios, evaluation ---------- */}
      {seen.core && (
        <div className={tab === "core" ? "flex flex-col gap-4" : "hidden"}>
          <CoreBench active={active} features={features} defaults={defaults} />
        </div>
      )}

      {/* ----------------------------- model race ---------------------------- */}
      <div className={tab === "models" ? "grid gap-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-start" : "hidden"}>
        <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-model-race>
          <p className="kicker">Model race</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            Two candidates, same levers
          </h2>
          <p className="mt-2 text-[12.5px] leading-relaxed text-ink-soft">
            Both were fitted on the same {lab.surrogate?.n_samples ?? "—"} full road-network runs. The boosted trees
            stay as the selected surrogate because they scored higher on held-out runs: the valley outlook is
            the full road-network run itself. The neural network is kept as a live comparison, never as the surrogate.
          </p>
          <div className="mt-4 grid gap-2.5 sm:grid-cols-2">
            {[boosted, mlp].filter(Boolean).map((c) => {
              const isTrees = c.kind === "boosted_trees";
              const p = isTrees ? boostedPred : mlpPred;
              return (
                <div
                  key={c.name}
                  className={`rounded-md border px-3.5 py-3 ${
                    c.selected ? "border-glacier/50 bg-glacier/[0.08]" : "border-ink-line bg-white/[0.03]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] font-semibold text-ink-soft">
                      {isTrees ? "Boosted trees" : "Neural network · MLP"}
                    </p>
                    <span className={`rounded-md border px-1.5 py-0.5 text-[11px] font-semibold ${c.selected ? "border-glacier/60 text-[#bfe6f0]" : "border-white/15 text-ink-mute"}`}>
                      {c.selected ? "selected surrogate" : "comparison"}
                    </span>
                  </div>
                  <p className="mt-2 font-display text-[16px] font-semibold leading-snug text-white">{c.name}</p>
                  <div className="mt-1 flex items-baseline gap-1.5">
                    <span className="font-display text-[38px] font-semibold leading-none tracking-[-0.02em] text-ink">
                      {p ? fmtVal("loading_snow_cm", p.loading_snow_cm) : "…"}
                    </span>
                    <span className="text-[11px] text-ink-mute">cm fresh snow</span>
                  </div>
                  <dl className="mt-3 space-y-1 text-[11px] text-ink-soft">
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
            <p className="mt-3 rounded-md border border-white/10 bg-white/[0.03] px-3 py-2 text-[11px] leading-relaxed text-ink-soft">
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
              <p className="kicker">Response curves</p>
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
                  className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                    curveMetric === k
                      ? "border-glacier bg-glacier/20 text-white"
                      : "border-ink-line text-ink-mute hover:border-white/35 hover:text-white"
                  }`}
                >
                  {TARGETS[k].short}
                </button>
              ))}
            </div>
          </div>
          <p className="mt-2 text-[12.5px] leading-relaxed text-ink-soft">
            Each curve moves one lever across its trained range with the rest held at your current setting
            (dot = you). Flat stretches mean the model sees no further change there.
          </p>
          <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
            {features.map((k) => {
              const c = curves[k];
              const ys = c?.y?.[curveMetric];
              if (!Array.isArray(c?.x) || !Array.isArray(ys)) return null;
              return (
                <div key={k} className="rounded-md border border-white/10 bg-[#0a1626]/70 px-2.5 pb-1 pt-2" data-curve={k}>
                  <p className="flex items-baseline justify-between gap-2 text-[11px] font-semibold text-ink-soft">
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
      {tab === "storm" && (
      <section className="sheet relative overflow-hidden px-5 pb-5 pt-5 sm:px-6">
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
          <div className="max-w-[58ch]">
            <p className="kicker">Hand-off to KangriNAV</p>
            <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
              Take this storm to the citizen app
            </h2>
            <p className="mt-2 text-[12.5px] leading-relaxed text-ink-soft">
              Opens KangriNAV at {NAV_POINT.label} with{" "}
              <strong className="font-semibold text-ink">{shareCm != null ? `${shareCm} cm` : "…"}</strong> of lying
              snow: this storm&apos;s fresh-snow figure from the same full road-network run, so the road graph can
              route the nearest care and show the delay along the way. It is read as a shared-lab depth there, not the
              forecast.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={navLink}
              data-lab-link
              className="btn border-glacier bg-glacier text-[#07111f] hover:border-white hover:bg-white"
            >
              Open in KangriNAV
            </a>
            <button type="button" onClick={copyNavLink} className="btn border-white/20 text-ink-soft hover:border-white/50 hover:text-white">
              {copied ? "Link copied" : "Copy link"}
            </button>
          </div>
        </div>
      </section>
      )}
    </Shell>
  );
}

/* ------------------------------------------------------------------ shell */

const TABS = [
  { id: "storm", label: "Storm and twin" },
  { id: "valley", label: "Valley map" },
  { id: "stress", label: "Stress tests" },
  { id: "core", label: "Scenarios and checks" },
  { id: "models", label: "Models" },
];
const tabFromHash = () => {
  const id = window.location.hash.slice(1);
  return TABS.some((x) => x.id === id) ? id : "storm";
};

function Tabs({ tab, className }) {
  return (
    <nav aria-label="KangriLAB sections" className={className}>
      {TABS.map((x) => (
        <a key={x.id} href={`#${x.id}`} className="bar-tab" aria-current={tab === x.id ? "page" : undefined}>
          {x.label}
        </a>
      ))}
    </nav>
  );
}

/** The storm every section is scored against, kept in view outside the design tab. */
function StormStrip({ pred, name, loading }) {
  const items = [
    ["Fresh snow, heaviest 24 h", "loading_snow_cm", "cm"],
    ["Lose vehicle access", "n_losing_access", "of 52"],
    ["Slowest tenth to care", "p90_effective_min", "min"],
  ];
  return (
    <section className="flex flex-wrap items-center gap-x-8 gap-y-3 border-b border-ink-line pb-4" aria-label="Current storm" data-storm-strip>
      <p className="text-[14px] font-semibold text-white">{name}</p>
      <dl className="flex flex-wrap gap-x-8 gap-y-2">
        {items.map(([l, k, u]) => (
          <div key={k} className="flex items-baseline gap-2 text-[13px]">
            <dt className="text-ink-mute">{l}</dt>
            <dd className="text-[16px] font-semibold text-white">
              {pred ? fmtVal(k, pred[k]) : "…"} <span className="text-[13px] font-normal text-ink-soft">{u}</span>
            </dd>
          </div>
        ))}
      </dl>
      {loading && <span className="text-[13px] text-glacier">Running the road network…</span>}
      <a href="#storm" className="btn-quiet sm:ml-auto">Change storm</a>
    </section>
  );
}

function Shell({ children, core, tab }) {
  return (
    <div className="contours relative min-h-screen font-sans text-ink">
      <header className="sticky top-0 z-[1200]">
        <div className="bar">
          <a href="#storm" className="flex shrink-0 items-center gap-2.5" aria-label="KangriLAB home">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M1.5 19 9 5.5l4.2 7.4 2.6-4.2L22.5 19" stroke="#f1f6fa" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
              <path d="M6 14.2h5.2M14.4 14.2h4" stroke="#56c4dc" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
            <span className="text-[17px] font-semibold tracking-[0.04em] text-white">KANGRI</span>
            <span className="text-[15px] text-ink-soft">Lab</span>
          </a>
          {tab ? <Tabs tab={tab} className="hidden min-w-0 flex-1 items-stretch lg:flex" /> : <span className="flex-1" />}
          <details className="relative ml-auto flex items-center [&>summary]:list-none">
            <summary className="btn-quiet cursor-pointer">Other apps</summary>
            <div className="menu">
              <a href={TWIN_URL} target="_blank" rel="noreferrer" data-lab-twin-link className="menu-item">
                KANGRI Operations <span className="text-[12px] text-ink-mute">new tab</span>
              </a>
              <a href={NAV_URL} target="_blank" rel="noreferrer" data-lab-nav-link className="menu-item">
                KangriNAV phone app <span className="text-[12px] text-ink-mute">new tab</span>
              </a>
            </div>
          </details>
        </div>
        {tab && (
          <Tabs tab={tab} className="flex h-11 items-stretch overflow-x-auto border-b border-ink-line bg-[#0a1626] px-1 [scrollbar-width:none] lg:hidden" />
        )}
      </header>
      <main className={`mx-auto flex w-full flex-col gap-4 px-4 pb-10 sm:px-6 ${tab === "storm" ? "max-w-[1800px] pt-4" : "max-w-[1280px] pt-6"}`}>{children}</main>
      <footer className="mx-auto w-full max-w-[1280px] px-4 pb-8 text-[13px] leading-relaxed text-ink-mute sm:px-6">
        <p className="max-w-[90ch]">
          Research simulation, not operational advice. Valley results come from the full road-network run on a fixed
          Open-Meteo snapshot, not the live weather. Curves and stress statistics are computed on the fitted surrogate
          and are not weather or climate probabilities.
        </p>
        {core ? (
          <p className="mt-2">
            Kangri Core {core.core_version}, model {core.model_version}, built{" "}
            {String(core.artifact_generated_at_utc || "").replace("T", " ").replace("+00:00", " UTC")}
          </p>
        ) : null}
      </footer>
    </div>
  );
}
