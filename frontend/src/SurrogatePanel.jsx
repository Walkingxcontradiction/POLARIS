import { useEffect, useMemo, useState } from "react";
import { API_URL, AUDIENCE_HEADERS, postJson } from "./api.js";
import { fmtLever } from "./ui.js";

/**
 * "Inside the surrogate" panel for Snow Lab.
 *
 * Draws what the backend actually loaded (GET /surrogate) and its live state
 * at the current lever settings (POST /surrogate/trace). Two real fitted models
 * were trained on the same 131 KangriNAV runs:
 *  - gradient-boosted trees: the selected surrogate emulator (mean held-out
 *    R² 0.881). It is reported beside the full road-network outlook as a
 *    comparison and drives the trace/curves/stress bench — the outlook itself
 *    is the road-network run. The panel shows the five standardised lever
 *    inputs, one head per target of boosted trees with each tree's leaf value
 *    at this setting.
 *  - a neural network (MLP, 5 → 64 → 32 → 8): scored 0.792 on the same
 *    held-out runs, so it is not the selected surrogate, but it is real,
 *    kept in the artifact, and can be run live here: every weight it learned,
 *    each neuron's activation and its own lever response curves.
 * A switch picks which candidate is drawn; the copy never claims the selected
 * model is a neural network, and never hides that the MLP is one.
 */

/** Display metadata for the surrogate's targets (shapes match /surrogate heads). */
const HEAD_META = {
  loading_snow_cm: { label: "Fresh snow, heaviest 24 h", short: "Fresh snow", unit: "cm", digits: 1 },
  valley_snow_cm: { label: "Snow at the valley floor", short: "Valley snow", unit: "cm · total", digits: 1 },
  valley_rain_mm: { label: "Rain at the valley floor", short: "Valley rain", unit: "mm", digits: 1 },
  median_effective_min: { label: "Median journey to care", short: "Median journey", unit: "min", digits: 1 },
  p90_effective_min: { label: "Slowest tenth, journey to care", short: "Slowest tenth", unit: "min", digits: 1 },
  n_over_2h: { label: "Settlements over 2 h from care", short: "Over 2 h", unit: "of 52", digits: 0 },
  n_losing_access: { label: "Settlements losing vehicle access", short: "Losing access", unit: "of 52", digits: 0 },
  n_over_4h: { label: "Settlements over 4 h from care", short: "Over 4 h", unit: "of 52", digits: 0 },
};
/** Zero in every training run; kept out of the view, as everywhere else on the dashboard. */
const HIDDEN_HEADS = new Set(["n_over_4h"]);
const SHORT_FEATURE = {
  precip_multiplier: "precipitation",
  temperature_offset_c: "temperature",
  humidity_offset_pct: "humidity",
  duration_multiplier: "duration",
  orographic_gradient_pct_per_km: "orography",
};

/** Structure never changes for a bundled artifact, so keep it across tab switches.
 *  Keyed by candidate name; "default" is whichever model the backend selected. */
const structureCache = {};

/* ---------- number formatting ---------- */

function fmtHead(key, value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const digits = HEAD_META[key]?.digits ?? 1;
  return digits === 0 ? Math.round(n).toLocaleString("en-GB") : n.toFixed(digits);
}

const signedStr = (n, d) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(d)}`;

function trainedLabel(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${d.toLocaleString("en-GB", {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
    hour12: false, timeZone: "UTC",
  })} UTC`;
}

/* ---------- shared geometry for the tree strips ---------- */

/**
 * One tick per boosted tree: the leaf value this setting lands on, drawn above
 * the baseline when positive and below when negative. Bars are scaled to the
 * largest leaf in the head at this setting, with a floor so every contributing
 * tree stays visible. Built as two paths (positive, negative) rather than
 * hundreds of DOM nodes.
 */
function stripGeometry(contribs, x0, width, base, half) {
  const n = contribs.length;
  let maxAbs = 0;
  for (const v of contribs) {
    const a = Math.abs(v);
    if (a > maxAbs) maxAbs = a;
  }
  let pos = "";
  let neg = "";
  if (n > 0 && maxAbs > 0) {
    for (let i = 0; i < n; i++) {
      const v = contribs[i];
      if (v === 0) continue;
      const h = Math.max(0.7, (Math.abs(v) / maxAbs) * half);
      const x = (x0 + ((i + 0.5) * width) / n).toFixed(2);
      const seg = `M${x} ${base.toFixed(2)}V${(v > 0 ? base - h : base + h).toFixed(2)}`;
      if (v > 0) pos += seg;
      else neg += seg;
    }
  }
  return { pos, neg };
}

/** Sub-line under a head's name: held-out scores normally, split use when a lever is focused. */
function headSubline(head, focusKey) {
  if (focusKey) {
    const n = head.splits?.[focusKey] || 0;
    const pct = head.n_splits > 0 ? Math.round((n / head.n_splits) * 100) : 0;
    return `${SHORT_FEATURE[focusKey] || focusKey} · ${n.toLocaleString("en-GB")} / ${Number(head.n_splits).toLocaleString("en-GB")} splits · ${pct} %`;
  }
  const meta = HEAD_META[head.key] || {};
  const unit = meta.digits === 0 ? "" : ` ${(meta.unit || "").split(" ")[0]}`;
  const r2 = head.r2 != null ? Number(head.r2).toFixed(2) : "—";
  const mae = head.mae != null ? Number(head.mae).toFixed(1) : "—";
  return `held-out R² ${r2} · MAE ${mae}${unit}`;
}

const keyActivate = (fn) => (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    fn();
  }
};

/* ---------- desktop: the whole graph as one SVG ---------- */

const VB_W = 1080;
const VB_H = 592;
const IN_X = 8;
const IN_W = 184;
const IN_H = 60;
const IN_TOP0 = 44;
const IN_STEP = 120;
const Z_X = 238;
const Z_W = 62;
const Z_H = 22;
const HEAD_X = 372;
const HEAD_W = 692;
const HEAD_H = 54;
const HEAD_TOP0 = 48;
const HEAD_STEP = 80;
const STRIP_X = 604;
const STRIP_W = 296;
const inTop = (i) => IN_TOP0 + i * IN_STEP;
const inCy = (i) => inTop(i) + IN_H / 2;
const headTop = (i) => HEAD_TOP0 + i * HEAD_STEP;

const MONO = '"IBM Plex Mono", ui-monospace, monospace';
const SANS = '"IBM Plex Sans", ui-sans-serif, system-ui, sans-serif';

function ModelGraph({ inputs, heads, trace, focusKey, onFocus, selOutput, onSelectOutput }) {
  const params = trace.params || {};
  const z = trace.z || {};
  const contributions = trace.contributions || {};
  const prediction = trace.prediction || {};

  return (
    <svg
      viewBox={`0 0 ${VB_W} ${VB_H}`}
      className="block h-auto w-full select-none"
      role="group"
      aria-label="The fitted surrogate: five lever inputs, standardised, feeding seven shown target heads of 300 boosted trees each"
    >
      {/* column headers */}
      <g fontFamily={MONO} fontSize="8" letterSpacing="1.3" fill="#6f6c62">
        <text x={IN_X} y="20">LEVERS · 5 INPUTS</text>
        <text x={Z_X} y="20">STANDARDISED · Z</text>
        <text x={HEAD_X + 16} y="20">7 TARGET HEADS · {heads[0]?.n_trees ?? 300} BOOSTED TREES EACH</text>
        <text x={VB_W - 14} y="20" textAnchor="end">PREDICTION</text>
      </g>

      {/* links: standardised input -> every head. Width = share of that head's splits. */}
      <g fill="none">
        {inputs.map((inp, ii) =>
          heads.map((h, hi) => {
            const share = h.n_splits > 0 ? (h.splits?.[inp.key] || 0) / h.n_splits : 0;
            const isFocus = focusKey === inp.key;
            const dim = focusKey != null && !isFocus;
            const y0 = inCy(ii);
            const cy = headTop(hi) + HEAD_H / 2;
            const d = `M ${Z_X + Z_W} ${y0} C ${Z_X + Z_W + 36} ${y0}, ${HEAD_X - 36} ${cy}, ${HEAD_X} ${cy}`;
            return (
              <path
                key={`${inp.key}-${h.key}`}
                d={d}
                stroke={isFocus ? "#1f6a85" : "#16191c"}
                strokeOpacity={dim ? 0.05 : isFocus ? 0.9 : 0.15}
                strokeWidth={isFocus ? 1.2 + 7 * share : 0.9 + 4 * share}
                style={{ transition: "stroke-opacity 0.25s ease, stroke-width 0.25s ease" }}
              />
            );
          })
        )}
      </g>

      {/* inputs and their standardised values */}
      {inputs.map((inp, i) => {
        const top = inTop(i);
        const cy = inCy(i);
        const v = Number(params[inp.key] ?? inp.default);
        const pct = Math.max(0, Math.min(1, (v - inp.min) / (inp.max - inp.min || 1)));
        const defPct = Math.max(0, Math.min(1, (inp.default - inp.min) / (inp.max - inp.min || 1)));
        const moved = Math.abs(v - inp.default) > 1e-9;
        const on = focusKey === inp.key;
        const zv = z[inp.key];
        const barX = IN_X + 14;
        const barW = IN_W - 28;
        return (
          <g key={inp.key}>
            <line
              x1={IN_X + IN_W}
              y1={cy}
              x2={Z_X}
              y2={cy}
              stroke="#16191c"
              strokeOpacity={on ? 0.6 : 0.22}
              strokeWidth="1"
            />
            <g
              role="button"
              tabIndex={0}
              aria-pressed={on}
              aria-label={`${inp.label}, ${fmtLever(inp.key, v)}. ${on ? "Showing" : "Show"} which heads split on this lever.`}
              className="cursor-pointer outline-none"
              onClick={() => onFocus(on ? null : inp.key)}
              onKeyDown={keyActivate(() => onFocus(on ? null : inp.key))}
            >
              <rect
                x={IN_X}
                y={top}
                width={IN_W}
                height={IN_H}
                fill={on ? "#ffffff" : "#fbf9f3"}
                stroke={on ? "#1f6a85" : "#16191c"}
                strokeOpacity={on ? 1 : 0.28}
                strokeWidth={on ? 2 : 1}
                style={{ transition: "fill 0.2s ease, stroke-opacity 0.2s ease" }}
              />
              {on && <rect x={IN_X} y={top} width="4" height={IN_H} fill="#1f6a85" />}
              <text
                x={barX}
                y={top + 18}
                fontFamily={MONO}
                fontSize="8.5"
                letterSpacing="1.1"
                fill="#6f6c62"
              >
                {inp.label.toUpperCase()}
                {moved ? " · MOVED" : ""}
              </text>
              <text x={barX} y={top + 38} fontFamily={MONO} fontSize="15" fontWeight="600" fill="#16191c">
                {fmtLever(inp.key, v)}
              </text>
              <rect x={barX} y={top + 47} width={barW} height="3" fill="#16191c" fillOpacity="0.12" />
              <rect x={barX} y={top + 47} width={barW * pct} height="3" fill={on ? "#1f6a85" : "#16191c"} />
              <line
                x1={barX + barW * defPct}
                y1={top + 44}
                x2={barX + barW * defPct}
                y2={top + 53}
                stroke="#16191c"
                strokeOpacity="0.4"
                strokeWidth="1"
              />
            </g>

            {/* standardised value z = (x - mean) / scale */}
            <g pointerEvents="none">
              <rect
                x={Z_X}
                y={cy - Z_H / 2}
                width={Z_W}
                height={Z_H}
                fill="#fbf9f3"
                stroke="#16191c"
                strokeOpacity={on ? 0.8 : 0.2}
                strokeWidth="1"
              />
              <text
                x={Z_X + Z_W / 2}
                y={cy + 3.5}
                textAnchor="middle"
                fontFamily={MONO}
                fontSize="10"
                fill={on ? "#16191c" : "#3c4045"}
              >
                {zv == null ? "…" : `z ${zv >= 0 ? "+" : "−"}${Math.abs(zv).toFixed(2)}`}
              </text>
            </g>
          </g>
        );
      })}

      {/* target heads: one row per target */}
      {heads.map((h, i) => {
        const meta = HEAD_META[h.key] || { label: h.key, unit: "", digits: 1 };
        const top = headTop(i);
        const on = selOutput === h.key;
        const strip = stripGeometry(contributions[h.key] || [], STRIP_X, STRIP_W, top + 30, 16);
        return (
          <g
            key={h.key}
            role="button"
            tabIndex={0}
            aria-pressed={on}
            aria-label={`${meta.label} head. Prediction ${fmtHead(h.key, prediction[h.key])} ${meta.unit}. ${on ? "Shown" : "Show"} in the response charts.`}
            className="cursor-pointer outline-none"
            onClick={() => onSelectOutput(h.key)}
            onKeyDown={keyActivate(() => onSelectOutput(h.key))}
          >
            <rect
              x={HEAD_X}
              y={top}
              width={HEAD_W}
              height={HEAD_H}
              fill={on ? "#ffffff" : "#fbf9f3"}
              stroke="#16191c"
              strokeOpacity={on ? 1 : 0.16}
              strokeWidth={on ? 1.6 : 1}
              style={{ transition: "fill 0.2s ease, stroke-opacity 0.2s ease" }}
            />
            {on && <rect x={HEAD_X} y={top} width="4" height={HEAD_H} fill="#16191c" />}
            <text x={HEAD_X + 16} y={top + 22} fontFamily={SANS} fontSize="11.5" fontWeight="600" fill="#16191c">
              {meta.label}
            </text>
            <text
              x={HEAD_X + 16}
              y={top + 38}
              fontFamily={MONO}
              fontSize="8"
              letterSpacing="0.3"
              fill="#6f6c62"
            >
              {headSubline(h, focusKey)}
            </text>

            {/* the trees' leaf values for this setting */}
            <line
              x1={STRIP_X - 6}
              y1={top + 30}
              x2={STRIP_X + STRIP_W + 6}
              y2={top + 30}
              stroke="#16191c"
              strokeOpacity="0.14"
              strokeWidth="1"
            />
            {strip.pos && <path d={strip.pos} fill="none" stroke="#16191c" strokeWidth="0.62" opacity="0.86" />}
            {strip.neg && <path d={strip.neg} fill="none" stroke="#cf432b" strokeWidth="0.62" opacity="0.82" />}

            <text
              x={HEAD_X + HEAD_W - 14}
              y={top + 28}
              textAnchor="end"
              fontFamily={MONO}
              fontSize="16"
              fontWeight="600"
              fill="#16191c"
            >
              {fmtHead(h.key, prediction[h.key])}
            </text>
            <text
              x={HEAD_X + HEAD_W - 14}
              y={top + 42}
              textAnchor="end"
              fontFamily={MONO}
              fontSize="7.5"
              letterSpacing="0.8"
              fill="#6f6c62"
            >
              {meta.unit.toUpperCase()}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/* ---------- below xl: the same model as a stacked list ---------- */

function CompactModel({ inputs, heads, trace, focusKey, onFocus, selOutput, onSelectOutput }) {
  const params = trace.params || {};
  const z = trace.z || {};
  const contributions = trace.contributions || {};
  const prediction = trace.prediction || {};
  return (
    <div>
      <p className="kicker">Levers → standardised → every head</p>
      <div className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-3">
        {inputs.map((inp) => {
          const v = Number(params[inp.key] ?? inp.default);
          const moved = Math.abs(v - inp.default) > 1e-9;
          const on = focusKey === inp.key;
          const zv = z[inp.key];
          return (
            <button
              key={inp.key}
              type="button"
              aria-pressed={on}
              onClick={() => onFocus(on ? null : inp.key)}
              className={`flex flex-col items-start border px-2.5 py-2 text-left transition ${
                on ? "border-glacier bg-paper-light" : "border-ink/20 bg-paper-light/70 hover:border-ink/50"
              }`}
            >
              <span className="font-mono text-[8px] uppercase leading-snug tracking-[0.12em] text-ink-mute">
                {inp.label}
                {moved ? " · moved" : ""}
              </span>
              <span className="mt-0.5 font-mono text-[13px] font-semibold text-ink">{fmtLever(inp.key, v)}</span>
              <span className="mt-0.5 font-mono text-[8px] text-ink-soft">
                {zv == null ? "…" : `z ${zv >= 0 ? "+" : "−"}${Math.abs(zv).toFixed(2)}`} → all heads
              </span>
            </button>
          );
        })}
      </div>

      <p className="kicker mt-4">Target heads · {heads[0]?.n_trees ?? 300} boosted trees each</p>
      <div className="mt-2 flex flex-col gap-1.5">
        {heads.map((h) => {
          const meta = HEAD_META[h.key] || { label: h.key, unit: "", digits: 1 };
          const on = selOutput === h.key;
          const strip = stripGeometry(contributions[h.key] || [], 0, 300, 15, 12);
          return (
            <button
              key={h.key}
              type="button"
              aria-pressed={on}
              onClick={() => onSelectOutput(h.key)}
              className={`block w-full border px-2.5 py-2 text-left transition ${
                on ? "border-ink bg-paper-light" : "border-ink/15 bg-paper-light/70 hover:border-ink/40"
              }`}
            >
              <span className="flex items-baseline justify-between gap-2">
                <span className="text-[11.5px] font-semibold leading-tight text-ink">{meta.label}</span>
                <span className="shrink-0 whitespace-nowrap font-mono text-[13px] font-semibold text-ink">
                  {fmtHead(h.key, prediction[h.key])}{" "}
                  <span className="text-[7.5px] font-normal uppercase tracking-[0.08em] text-ink-mute">
                    {meta.unit}
                  </span>
                </span>
              </span>
              <svg
                viewBox="0 0 300 30"
                preserveAspectRatio="none"
                className="mt-1.5 block h-[30px] w-full"
                aria-hidden="true"
              >
                <line
                  x1="0"
                  y1="15"
                  x2="300"
                  y2="15"
                  stroke="#16191c"
                  strokeOpacity="0.14"
                  strokeWidth="1"
                  vectorEffect="non-scaling-stroke"
                />
                {strip.pos && (
                  <path
                    d={strip.pos}
                    fill="none"
                    stroke="#16191c"
                    strokeWidth="0.8"
                    strokeOpacity="0.86"
                    vectorEffect="non-scaling-stroke"
                  />
                )}
                {strip.neg && (
                  <path
                    d={strip.neg}
                    fill="none"
                    stroke="#cf432b"
                    strokeWidth="0.8"
                    strokeOpacity="0.82"
                    vectorEffect="non-scaling-stroke"
                  />
                )}
              </svg>
              <span className="mt-1 block font-mono text-[8px] uppercase leading-snug tracking-[0.06em] text-ink-mute">
                {headSubline(h, focusKey)}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/* ---------- the neural-network candidate: layers, every weight, live activations ---------- */

const MLP_H1_X = 322;
const MLP_H2_X = 520;
const MLP_OUT_X = 706;
const MLP_OUT_W = 362;
const MLP_OUT_TOP0 = 46;
const MLP_OUT_STEP = 78;
const MLP_OUT_H = 58;
const MLP_Y0 = 32;
const MLP_Y1 = 566;

function layerYs(n) {
  const ys = [];
  for (let i = 0; i < n; i++) {
    ys.push(n <= 1 ? (MLP_Y0 + MLP_Y1) / 2 : MLP_Y0 + ((MLP_Y1 - MLP_Y0) * i) / (n - 1));
  }
  return ys;
}

function maxAbsOf(arr) {
  let m = 0;
  for (let i = 0; i < arr.length; i++) {
    const a = Math.abs(arr[i]);
    if (a > m) m = a;
  }
  return m || 1;
}

function maxPosOf(arr) {
  let m = 0;
  for (let i = 0; i < arr.length; i++) if (arr[i] > m) m = arr[i];
  return m || 1;
}

const mlpOutTop = (i) => MLP_OUT_TOP0 + i * MLP_OUT_STEP;

function NeuralGraph({ inputs, structure, trace }) {
  const params = trace.params || {};
  const act = trace.mlp?.layers || [];
  const a1 = act[0] || [];
  const a2 = act[1] || [];
  const a3 = act[2] || [];
  const layers = structure.layers || [];
  const outputs = layers[3] || { keys: [] };
  const weights = structure.weights || [];
  const nH1 = layers[1]?.size || 0;
  const nH2 = layers[2]?.size || 0;
  const allKeys = outputs.keys || [];
  const shown = allKeys
    .map((k, i) => ({ key: k, idx: i }))
    .filter((o) => !HIDDEN_HEADS.has(o.key));
  const shownKey = shown.map((o) => o.key).join("|");
  const y1 = useMemo(() => layerYs(nH1), [nH1]);
  const y2 = useMemo(() => layerYs(nH2), [nH2]);
  const preds = trace.candidate_predictions || {};
  const mlpName = structure.family;
  const otherName = Object.keys(preds).find((n) => n !== mlpName) || null;
  const other = otherName ? preds[otherName] : null;
  const otherShort = otherName && otherName.indexOf("boost") >= 0 ? "boosted trees" : otherName || "other model";

  const edges = useMemo(() => {
    const W0 = weights[0];
    const W1 = weights[1];
    const W2 = weights[2];
    const inE = [];
    const midE = [];
    const outE = [];
    if (!W0 || !W1 || !W2 || !y1.length || !y2.length || !shown.length) return { inE, midE, outE };
    const v0 = W0.values;
    const v1 = W1.values;
    const v2 = W2.values;
    const nOut = W2.shape[1];
    const m0 = maxAbsOf(v0);
    for (let inp = 0; inp < inputs.length && inp < 5; inp++) {
      for (let j = 0; j < nH1; j++) {
        const w = v0[inp * nH1 + j] || 0;
        if (!w) continue;
        inE.push({ x1: IN_X + IN_W, y1: inCy(inp), x2: MLP_H1_X, y2: y1[j], neg: w < 0, s: Math.abs(w) / m0 });
      }
    }
    // hidden 1 -> hidden 2: the strongest twelve incoming edges per neuron,
    // ranked by |weight × activation| so the live signal path is what shows.
    const picks = [];
    let gmax = 1e-9;
    for (let k = 0; k < nH2; k++) {
      const cands = [];
      for (let j = 0; j < nH1; j++) {
        const w = v1[j * nH2 + k] || 0;
        const s = Math.abs(w) * (a1[j] ?? 0);
        if (s > 0) cands.push({ j, w, s });
      }
      cands.sort((p, q) => q.s - p.s);
      for (const c of cands.slice(0, 12)) {
        picks.push({ x1: MLP_H1_X, y1: y1[c.j], x2: MLP_H2_X, y2: y2[k], neg: c.w < 0, s: c.s });
        if (c.s > gmax) gmax = c.s;
      }
    }
    for (const e of picks) midE.push({ ...e, s: e.s / gmax });
    // hidden 2 -> shown outputs: the strongest ten per output.
    const picksOut = [];
    let gmax2 = 1e-9;
    shown.forEach((o, si) => {
      const cands = [];
      for (let k = 0; k < nH2; k++) {
        const w = v2[k * nOut + o.idx] || 0;
        const s = Math.abs(w) * (a2[k] ?? 0);
        if (s > 0) cands.push({ k, w, s });
      }
      cands.sort((p, q) => q.s - p.s);
      for (const c of cands.slice(0, 10)) {
        picksOut.push({ x1: MLP_H2_X, y1: y2[c.k], x2: MLP_OUT_X, y2: mlpOutTop(si) + 29, neg: c.w < 0, s: c.s });
        if (c.s > gmax2) gmax2 = c.s;
      }
    });
    for (const e of picksOut) outE.push({ ...e, s: e.s / gmax2 });
    return { inE, midE, outE };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [weights, nH1, nH2, y1, y2, a1, a2, shownKey, inputs]);

  const m1 = maxPosOf(a1);
  const m2 = maxPosOf(a2);

  return (
    <svg
      viewBox={`0 0 ${VB_W} ${VB_H}`}
      className="block h-auto w-full select-none"
      role="group"
      aria-label="The fitted neural network candidate: five lever inputs, two hidden layers of 64 and 32 ReLU neurons, and seven shown output heads, with live activations at the current levers"
    >
      <g fontFamily={MONO} fontSize="8" letterSpacing="1.3" fill="#6f6c62">
        <text x={IN_X} y="18">LEVERS · 5 INPUTS</text>
        <text x={MLP_H1_X} y="18" textAnchor="middle">HIDDEN 1 · {nH1} RELU</text>
        <text x={MLP_H2_X} y="18" textAnchor="middle">HIDDEN 2 · {nH2} RELU</text>
        <text x={MLP_OUT_X + 12} y="18">OUTPUT · {shown.length} SHOWN HEADS</text>
        <text x={VB_W - 10} y="18" textAnchor="end">PREDICTION</text>
      </g>

      {/* input -> hidden 1: every fitted weight, 5 × nH1 */}
      <g fill="none">
        {edges.inE.map((e, i) => (
          <line
            key={`i${i}`}
            x1={e.x1}
            y1={e.y1}
            x2={e.x2}
            y2={e.y2}
            stroke={e.neg ? "#cf432b" : "#1f6a85"}
            strokeOpacity={0.04 + 0.34 * e.s}
            strokeWidth={0.4 + 1.1 * e.s}
          />
        ))}
        {edges.midE.map((e, i) => (
          <line
            key={`m${i}`}
            x1={e.x1}
            y1={e.y1}
            x2={e.x2}
            y2={e.y2}
            stroke={e.neg ? "#cf432b" : "#1f6a85"}
            strokeOpacity={0.1 + 0.75 * e.s}
            strokeWidth={0.45 + 1.7 * e.s}
          />
        ))}
        {edges.outE.map((e, i) => (
          <line
            key={`o${i}`}
            x1={e.x1}
            y1={e.y1}
            x2={e.x2}
            y2={e.y2}
            stroke={e.neg ? "#cf432b" : "#1f6a85"}
            strokeOpacity={0.1 + 0.7 * e.s}
            strokeWidth={0.45 + 1.5 * e.s}
          />
        ))}
      </g>

      {/* input cards */}
      {inputs.map((inp, i) => {
        const top = inTop(i);
        const v = Number(params[inp.key] ?? inp.default);
        const moved = Math.abs(v - inp.default) > 1e-9;
        const zv = trace.mlp?.z?.[inp.key];
        return (
          <g key={inp.key}>
            <rect
              x={IN_X}
              y={top}
              width={IN_W}
              height={IN_H}
              fill="#f4f0e6"
              stroke="#16191c"
              strokeOpacity={moved ? 0.6 : 0.25}
              strokeWidth="1"
            />
            <text x={IN_X + 10} y={top + 14} fontFamily={MONO} fontSize="7.5" letterSpacing="1" fill="#6f6c62">
              {(SHORT_FEATURE[inp.key] || inp.key).toUpperCase()}
              {moved ? " · MOVED" : ""}
            </text>
            <text x={IN_X + 10} y={top + 33} fontFamily={MONO} fontSize="13" fontWeight="600" fill="#16191c">
              {fmtLever(inp.key, v)}
            </text>
            <text x={IN_X + 10} y={top + 49} fontFamily={MONO} fontSize="7.5" fill="#6f6c62">
              {zv == null ? "…" : `z ${zv >= 0 ? "+" : "−"}${Math.abs(zv).toFixed(2)} → 64 neurons`}
            </text>
          </g>
        );
      })}

      {/* hidden 1 neurons: opacity = ReLU activation at this setting */}
      {y1.map((y, j) => {
        const a = a1[j] ?? 0;
        const t = Math.min(1, a / m1);
        return (
          <circle
            key={`h1-${j}`}
            cx={MLP_H1_X}
            cy={y}
            r={2.4 + 1.4 * t}
            fill="#1f6a85"
            fillOpacity={0.12 + 0.88 * t}
            stroke="#16191c"
            strokeOpacity="0.28"
            strokeWidth="0.5"
          />
        );
      })}

      {/* hidden 2 neurons */}
      {y2.map((y, k) => {
        const a = a2[k] ?? 0;
        const t = Math.min(1, a / m2);
        return (
          <circle
            key={`h2-${k}`}
            cx={MLP_H2_X}
            cy={y}
            r={3.4 + 1.8 * t}
            fill="#1f6a85"
            fillOpacity={0.12 + 0.88 * t}
            stroke="#16191c"
            strokeOpacity="0.3"
            strokeWidth="0.5"
          />
        );
      })}

      {/* outputs: the MLP's own prediction beside the other fitted model's */}
      {shown.map((o, si) => {
        const top = mlpOutTop(si);
        const meta = HEAD_META[o.key] || { label: o.key, unit: "", digits: 1 };
        const val = trace.prediction?.[o.key];
        const otherVal = other?.[o.key];
        const ov = a3[o.idx] ?? null;
        return (
          <g key={o.key}>
            <rect x={MLP_OUT_X} y={top} width={MLP_OUT_W} height={MLP_OUT_H} fill="#f4f0e6" stroke="#16191c" strokeOpacity="0.22" strokeWidth="1" />
            <circle
              cx={MLP_OUT_X}
              cy={top + 29}
              r="3.2"
              fill="#1f6a85"
              fillOpacity={ov == null ? 0.3 : 0.25 + 0.75 * Math.min(1, Math.abs(ov) / 40)}
            />
            <text x={MLP_OUT_X + 12} y={top + 17} fontFamily={SANS} fontSize="11.5" fontWeight="600" fill="#16191c">
              {meta.label}
            </text>
            <text x={MLP_OUT_X + 12} y={top + 45} fontFamily={MONO} fontSize="15" fontWeight="600" fill="#16191c">
              {fmtHead(o.key, val)}{" "}
              <tspan fontSize="7.5" fontWeight="400" fill="#6f6c62">
                {meta.unit}
              </tspan>
            </text>
            {otherVal != null && (
              <text x={MLP_OUT_X + MLP_OUT_W - 10} y={top + 45} textAnchor="end" fontFamily={MONO} fontSize="8" fill="#6f6c62">
                {otherShort} {fmtHead(o.key, otherVal)}
                {otherName === mlpName ? "" : ""}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

/* ---------- compact (below xl): the same network as live strips ---------- */

function MlpCompact({ inputs, structure, trace, heads, selOutput, onSelectOutput }) {
  const params = trace.params || {};
  const layers = structure.layers || [];
  const hidden = layers.filter((l) => l.kind === "hidden");
  const act = trace.mlp?.layers || [];
  const preds = trace.candidate_predictions || {};
  const mlpName = structure.family;
  const otherName = Object.keys(preds).find((n) => n !== mlpName) || null;
  const other = otherName ? preds[otherName] : null;
  const otherShort = otherName && otherName.indexOf("boost") >= 0 ? "boosted trees" : otherName || "";
  const z = trace.mlp?.z || {};

  return (
    <div>
      <p className="kicker">Layers · {layers.map((l) => l.size).join(" → ")}</p>
      <div className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-3">
        {inputs.map((inp) => {
          const v = Number(params[inp.key] ?? inp.default);
          const moved = Math.abs(v - inp.default) > 1e-9;
          const zv = z[inp.key];
          return (
            <div key={inp.key} className="border border-ink/20 bg-paper-light/70 px-2.5 py-2">
              <span className="block font-mono text-[8px] uppercase leading-snug tracking-[0.12em] text-ink-mute">
                {inp.label}
                {moved ? " · moved" : ""}
              </span>
              <span className="mt-0.5 block font-mono text-[13px] font-semibold text-ink">{fmtLever(inp.key, v)}</span>
              <span className="mt-0.5 block font-mono text-[8px] text-ink-soft">
                {zv == null ? "…" : `z ${zv >= 0 ? "+" : "−"}${Math.abs(zv).toFixed(2)}`}
              </span>
            </div>
          );
        })}
      </div>

      {hidden.map((layer, li) => {
        const a = act[li] || [];
        const max = Math.max(1e-9, ...a.map((x) => Math.max(0, x)));
        return (
          <div key={li} className="mt-3">
            <p className="font-mono text-[8px] uppercase tracking-[0.12em] text-ink-mute">
              Hidden {li + 1} · {layer.size} {String(layer.activation || "").toUpperCase()} neurons · square opacity = activation now
            </p>
            <div className="mt-1 flex flex-wrap gap-[2px]" aria-hidden="true">
              {a.map((x, j) => (
                <span
                  key={j}
                  className="inline-block h-[7px] w-[7px]"
                  style={{
                    background: "#1f6a85",
                    opacity: 0.1 + 0.9 * Math.min(1, Math.max(0, x) / max),
                  }}
                />
              ))}
            </div>
          </div>
        );
      })}

      <p className="kicker mt-4">Outputs · 7 shown heads (8 fitted)</p>
      <div className="mt-2 flex flex-col gap-1.5">
        {heads.map((h) => {
          const meta = HEAD_META[h.key] || { label: h.key, unit: "", digits: 1 };
          const on = selOutput === h.key;
          return (
            <button
              key={h.key}
              type="button"
              aria-pressed={on}
              onClick={() => onSelectOutput(h.key)}
              className={`block w-full border px-2.5 py-2 text-left transition ${
                on ? "border-ink bg-paper-light" : "border-ink/15 bg-paper-light/70 hover:border-ink/40"
              }`}
            >
              <span className="flex items-baseline justify-between gap-2">
                <span className="text-[11.5px] font-semibold leading-tight text-ink">{meta.label}</span>
                <span className="shrink-0 whitespace-nowrap font-mono text-[13px] font-semibold text-ink">
                  {fmtHead(h.key, trace.prediction?.[h.key])}{" "}
                  <span className="text-[7.5px] font-normal uppercase tracking-[0.08em] text-ink-mute">
                    {meta.unit}
                  </span>
                </span>
              </span>
              <span className="mt-1 block font-mono text-[8px] uppercase leading-snug tracking-[0.06em] text-ink-mute">
                {h.r2 != null ? `held-out R² ${Number(h.r2).toFixed(2)} · MAE ${Number(h.mae).toFixed(1)}` : "held-out score not available"}
                {other && other[h.key] != null ? ` · ${otherShort} ${fmtHead(h.key, other[h.key])}` : ""}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/* ---------- same levers, both fitted candidates side by side ---------- */

function CandidateTable({ trace, heads }) {
  const preds = trace.candidate_predictions || {};
  const cands = trace.candidates || [];
  const mlp = cands.find((c) => c.kind === "mlp");
  const boosted = cands.find((c) => c.kind === "boosted_trees");
  if (!mlp || !boosted) return null;
  return (
    <div className="mt-4 overflow-x-auto border border-ink/15">
      <table className="w-full min-w-[520px] border-collapse text-left">
        <thead>
          <tr className="bg-paper-light/80 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
            <th className="border-b border-ink/15 px-3 py-2 font-medium">Target (same levers)</th>
            <th className="border-b border-ink/15 px-3 py-2 font-medium">{boosted.name} · selected</th>
            <th className="border-b border-ink/15 px-3 py-2 font-medium">{mlp.name} · not selected</th>
            <th className="border-b border-ink/15 px-3 py-2 font-medium">Held-out R²</th>
          </tr>
        </thead>
        <tbody>
          {heads.map((h) => {
            const meta = HEAD_META[h.key] || { label: h.key, unit: "", digits: 1 };
            return (
              <tr key={h.key} className="align-baseline">
                <td className="border-b border-ink/10 px-3 py-1.5 text-[11.5px] leading-snug text-ink-soft">{meta.label}</td>
                <td className="border-b border-ink/10 px-3 py-1.5 font-mono text-[11.5px] font-semibold text-ink">
                  {fmtHead(h.key, preds[boosted.name]?.[h.key])}
                </td>
                <td className="border-b border-ink/10 px-3 py-1.5 font-mono text-[11.5px] font-semibold text-ink">
                  {fmtHead(h.key, preds[mlp.name]?.[h.key])}
                </td>
                <td className="border-b border-ink/10 px-3 py-1.5 font-mono text-[9px] uppercase tracking-[0.06em] text-ink-mute">
                  {Number(boosted.metrics?.[h.key]?.r2 ?? 0).toFixed(2)} vs {Number(mlp.metrics?.[h.key]?.r2 ?? 0).toFixed(2)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- response charts: one lever swept at a time ---------- */

const CHART_W = 180;
const CHART_H = 56;

function SweepChart({ input, curve, targetKey, current, focused }) {
  const meta = HEAD_META[targetKey] || { digits: 1, unit: "" };
  const digits = meta.digits ?? 1;
  const xs = curve?.x || [];
  const ys = curve?.y?.[targetKey] || [];
  const n = xs.length;
  const padX = 2;
  const padY = 6;
  let shape = null;
  let delta = 0;
  if (n > 1) {
    const yMin = Math.min(...ys);
    const yMax = Math.max(...ys);
    delta = ys[n - 1] - ys[0];
    const flat = yMax === yMin;
    const lo = flat ? yMin - 0.5 : yMin;
    const hi = flat ? yMax + 0.5 : yMax;
    const sx = (v) => padX + ((v - xs[0]) / (xs[n - 1] - xs[0] || 1)) * (CHART_W - 2 * padX);
    const sy = (v) => CHART_H - padY - ((v - lo) / (hi - lo)) * (CHART_H - 2 * padY);
    const d = xs.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(2)} ${sy(ys[i]).toFixed(2)}`).join(" ");
    // Where the lever sits now: linearly interpolate between curve points.
    const cx = Math.max(xs[0], Math.min(xs[n - 1], Number(current)));
    let i = 1;
    while (i < n - 1 && xs[i] < cx) i++;
    const t = (cx - xs[i - 1]) / (xs[i] - xs[i - 1] || 1);
    const cv = ys[i - 1] + t * (ys[i] - ys[i - 1]);
    shape = (
      <>
        <path
          d={d}
          fill="none"
          stroke={focused ? "#1f6a85" : "#16191c"}
          strokeWidth="1.6"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        <line
          x1={sx(cx)}
          y1={padY - 3}
          x2={sx(cx)}
          y2={CHART_H - padY + 3}
          stroke="#16191c"
          strokeOpacity="0.3"
          strokeWidth="1"
          strokeDasharray="2 2"
        />
        <circle cx={sx(cx)} cy={sy(cv)} r="3.2" fill="#cf432b" stroke="#fbf9f3" strokeWidth="1.2" />
      </>
    );
  }
  const isFlat = Math.abs(delta) < 0.5 * 10 ** -digits;
  const unit = meta.digits === 0 ? "settlements" : (meta.unit || "").split(" ")[0];
  return (
    <div
      className={`flex flex-col border px-2.5 py-2 transition-colors ${
        focused ? "border-glacier bg-paper-light" : "border-ink/15 bg-paper-light/60"
      }`}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-semibold leading-tight text-ink">{input.label}</span>
        <span className="shrink-0 font-mono text-[9.5px] text-ink-soft">
          {fmtLever(input.key, current)}
        </span>
      </div>
      <div className="mt-1.5">
        {shape ? (
          <svg viewBox={`0 0 ${CHART_W} ${CHART_H}`} className="block h-auto w-full" aria-hidden="true">
            {shape}
          </svg>
        ) : (
          <div className="h-[40px] border border-dashed border-ink/15" aria-hidden="true" />
        )}
      </div>
      <div className="mt-1 flex justify-between font-mono text-[7.5px] leading-none text-ink-mute">
        <span>{fmtLever(input.key, input.min)}</span>
        <span>{fmtLever(input.key, input.max)}</span>
      </div>
      <p className="mt-1.5 font-mono text-[8px] uppercase leading-relaxed tracking-[0.06em] text-ink-soft">
        {isFlat ? "flat across the range here" : `full-range swing ${signedStr(delta, 1)} ${unit}`}
      </p>
    </div>
  );
}

/* ---------- panel ---------- */

const chipClass = (on) =>
  `shrink-0 border px-2 py-1.5 font-mono text-[9px] font-medium uppercase tracking-[0.12em] transition ${
    on ? "border-ink bg-ink text-paper" : "border-ink/25 text-ink-soft hover:border-ink hover:text-ink"
  }`;

function PanelShell({ title, children, controls }) {
  return (
    <section className="sheet px-4 py-5 sm:px-7 sm:py-6" aria-labelledby="model-view-title">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="kicker text-signal">Inside the surrogate · live view of the fitted emulator</p>
          <h3
            id="model-view-title"
            className="mt-1.5 font-display text-[24px] font-semibold leading-tight tracking-[-0.01em] text-ink"
          >
            {title}
          </h3>
        </div>
        {controls}
      </div>
      {children}
    </section>
  );
}

const CACHE_DEFAULT = "default";
const MLP_CANDIDATE = "neural (MLP)";

export default function SurrogatePanel({ active, paramKey }) {
  // null = whichever candidate the backend selected (the boosted trees).
  const [modelName, setModelName] = useState(null);
  const cacheKey = modelName || CACHE_DEFAULT;
  const [structure, setStructure] = useState(structureCache[cacheKey] || null);
  const [structureError, setStructureError] = useState(null);
  const [structureSeq, setStructureSeq] = useState(0);
  const [trace, setTrace] = useState(null);
  const [traceError, setTraceError] = useState(null);
  const [traceSeq, setTraceSeq] = useState(0);
  const [loading, setLoading] = useState(false);
  const [focusKey, setFocusKey] = useState(null);
  const [selOutput, setSelOutput] = useState("loading_snow_cm");

  // What the artifact is made of: fetched once per candidate, with two quiet retries.
  useEffect(() => {
    if (structureCache[cacheKey]) {
      setStructure(structureCache[cacheKey]);
      setStructureError(null);
      return undefined;
    }
    setStructure(null);
    let cancelled = false;
    let timer = null;
    let attempt = 0;
    setStructureError(null);
    const load = async () => {
      try {
        const url =
          `${API_URL}/v1/surrogate` + (modelName ? `?model=${encodeURIComponent(modelName)}` : "");
        const res = await fetch(url, { headers: AUDIENCE_HEADERS });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (cancelled) return;
        if (!json || json.available === false) {
          setStructureError(json?.reason || "The fitted model structure is not available.");
          return;
        }
        structureCache[cacheKey] = json;
        setStructure(json);
        setStructureError(null);
      } catch (e) {
        if (cancelled) return;
        attempt += 1;
        if (attempt < 3) timer = window.setTimeout(load, 1500 * attempt);
        else setStructureError(e.message || "Request failed");
      }
    };
    load();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structureSeq, modelName]);

  // Live state at the current slider settings; refreshed after a short pause in dragging.
  useEffect(() => {
    if (!structure) return undefined;
    const controller = new AbortController();
    setLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const body = { storm_params: active };
        if (modelName) body.model = modelName;
        const data = await postJson("/v1/outlook/trace", body, controller.signal);
        if (!data || data.available === false) {
          throw new Error(data?.reason || "The live model state is not available.");
        }
        setTrace(data);
        setTraceError(null);
      } catch (e) {
        if (e.name === "AbortError") return;
        setTraceError(e.message || "Request failed");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 240);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
    // paramKey captures every lever value; `active` is a new object each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structure, paramKey, traceSeq, modelName]);

  const heads = useMemo(
    () => (structure?.heads || []).filter((h) => !HIDDEN_HEADS.has(h.key)),
    [structure]
  );

  // The candidate switch exists only when the artifact carries both models.
  const candidates = Array.isArray(structure?.candidates) ? structure.candidates : [];
  const mlpCand = candidates.find((c) => c.kind === "mlp") || null;
  const selectedCand = candidates.find((c) => c.selected) || null;
  const mlpTrace = structure?.kind === "mlp";
  const switchRow =
    mlpCand && selectedCand ? (
      <div
        className="mt-1 flex flex-wrap items-center gap-1"
        role="group"
        aria-label="Which fitted model to view"
        data-model-switch
      >
        <button
          type="button"
          aria-pressed={!mlpTrace}
          onClick={() => setModelName(null)}
          className={chipClass(!mlpTrace)}
        >
          {selectedCand.name} · selected
        </button>
        <button
          type="button"
          aria-pressed={mlpTrace}
          onClick={() => setModelName(mlpCand.name)}
          className={chipClass(mlpTrace)}
        >
          Neural network · MLP
        </button>
      </div>
    ) : null;

  if (structureError) {
    return (
      <PanelShell title="The model, node by node" controls={switchRow}>
        <div className="mt-3 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
          <p>Could not read the fitted model: {structureError}</p>
          <button
            type="button"
            onClick={() => setStructureSeq((s) => s + 1)}
            className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </div>
      </PanelShell>
    );
  }

  if (!structure) {
    return (
      <PanelShell title="The model, node by node" controls={switchRow}>
        <p className="mt-2 text-[12.5px] leading-relaxed text-ink-soft">
          Reading the fitted model from the backend…
        </p>
        <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
          <div className="load-bar" />
        </div>
      </PanelShell>
    );
  }

  const inputs = structure.inputs || [];
  const totals = structure.totals || {};
  const focusInput = focusKey ? inputs.find((i) => i.key === focusKey) || null : null;
  const selHead = heads.find((h) => h.key === selOutput) || heads[0] || null;
  const selKey = selHead?.key || null;
  const selMeta = HEAD_META[selKey] || { label: selKey, short: selKey };
  const params = trace?.params || {};
  const curves = trace?.curves || {};
  const nPoints = trace?.curve_points ?? 21;
  const arch = structure.architecture || {};
  const isMlp = structure.kind === "mlp";
  const otherCand = isMlp ? selectedCand : mlpCand;
  const mlpHidden =
    (arch.hidden_layers && arch.hidden_layers.length ? arch.hidden_layers : [64, 32]).join(" → ");

  return (
    <PanelShell
      title={isMlp ? "The neural network candidate, neuron by neuron" : "The surrogate emulator, node by node"}
      controls={switchRow}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <p className="mt-2.5 max-w-[86ch] text-[12.5px] leading-relaxed text-ink-soft">
          {isMlp ? (
            <>
              What the backend actually loaded, drawn from the artifact rather than a sketch. This is the
              second fitted candidate: a real{" "}
              <strong className="font-semibold text-ink">neural network — a multilayer perceptron</strong>{" "}
              with {inputs.length} standardised lever inputs, two hidden layers ({mlpHidden} ReLU neurons)
              and {arch.n_outputs ?? 8} linear outputs: {Number(structure.n_weights || totals.weights || 0).toLocaleString("en-GB")}{" "}
              weights trained on the same {structure.n_samples} full KangriNAV runs as the boosted trees. It
              scored mean held-out R² {Number(structure.mean_heldout_r2).toFixed(3)} against{" "}
              {Number(otherCand?.mean_heldout_r2 ?? 0).toFixed(3)} for the boosted trees, so{" "}
              <strong className="font-semibold text-ink">it is not the selected surrogate</strong> —
              that stays the boosted trees (and the valley outlook itself is the full road-network run).
              It is kept here so you can see what the neural network predicts for the same levers. Every
              line below is a fitted weight; circle and square opacity is each neuron&apos;s activation
              right now.
            </>
          ) : (
            <>
              What the backend actually loaded, drawn from the artifact rather than a sketch. The selected
              surrogate emulator is a <strong className="font-semibold text-ink">{structure.family}</strong>{" "}
              ensemble — boosted trees, <strong className="font-semibold text-ink">not a neural network</strong>:
              there are no hidden layers of neurons. The valley outlook itself is the full road-network
              run, not this emulator; the emulator is reported beside it as a comparison and drives the
              trace, curves and stress bench. Five levers are standardised, and each of the{" "}
              {totals.heads} target heads adds the leaf values of its {heads[0]?.n_trees ?? 300} boosted
              trees to a baseline.{" "}
              {otherCand && (
                <>
                  A neural network was also fitted to the same {structure.n_samples} runs and scored mean
                  held-out R² {Number(otherCand.mean_heldout_r2).toFixed(3)} against{" "}
                  {Number(structure.mean_heldout_r2).toFixed(3)} here, so the boosted trees stay the selected
                  surrogate. Switch
                  to <strong className="font-semibold text-ink">Neural network · MLP</strong> above to see
                  it.{" "}
                </>
              )}
              <span className="hidden xl:inline">
                Click a lever to trace which heads split on it; click a head to change the response charts
                below.
              </span>
              <span className="xl:hidden">
                Tap a lever to see which heads split on it; tap a head to change the response charts below.
              </span>
            </>
          )}
        </p>
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <span className="border border-ink/25 px-2 py-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.16em] text-ink-soft">
            {isMlp
              ? `${Number(structure.n_weights || totals.weights || 0).toLocaleString("en-GB")} weights · ${mlpHidden} hidden`
              : `${Number(totals.trees || 0).toLocaleString("en-GB")} trees · ${heads.length} heads shown`}
          </span>
          <span className="flex items-center gap-1.5 font-mono text-[8.5px] uppercase tracking-[0.12em] text-ink-mute">
            <span
              className={`inline-block h-1.5 w-1.5 rounded-full ${loading ? "animate-pulse bg-ochre" : "bg-moss"}`}
              aria-hidden="true"
            />
            {loading ? "Evaluating" : "Up to date"}
          </span>
        </div>
      </div>

      {focusInput && !isMlp && (
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 border-l-2 border-glacier bg-glacier-soft/40 px-3 py-2 text-[11.5px] leading-snug text-ink-soft">
          <span>
            Tracing <strong className="font-semibold text-ink">{focusInput.label}</strong> (
            {fmtLever(focusInput.key, params[focusInput.key])}): line thickness is the share of each head&apos;s
            splits that use this lever.
          </span>
          <button
            type="button"
            onClick={() => setFocusKey(null)}
            className="ml-auto shrink-0 border border-ink/30 px-2 py-0.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-ink transition hover:border-ink hover:bg-ink hover:text-paper"
          >
            Show all levers
          </button>
        </div>
      )}

      {traceError && !trace && (
        <div className="mt-4 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
          <p>Could not read the model&apos;s live state: {traceError}</p>
          <button
            type="button"
            onClick={() => setTraceSeq((s) => s + 1)}
            className="mt-2 border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
          >
            Retry
          </button>
        </div>
      )}

      {!trace && !traceError && (
        <div className="mt-4">
          <p className="text-[12.5px] leading-relaxed text-ink-soft">
            Evaluating the fitted model at the current levers…
          </p>
          <div className="mt-3 h-[2px] w-full overflow-hidden bg-ink/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
        </div>
      )}

      {trace && (
        <>
          {traceError && (
            <div className="mt-3 flex flex-wrap items-center gap-2 border-l-2 border-signal bg-signal-soft/60 px-3 py-2 text-[11.5px] leading-snug text-signal-dark">
              <span>Could not refresh the live state ({traceError}); showing the last reading.</span>
              <button
                type="button"
                onClick={() => setTraceSeq((s) => s + 1)}
                className="border border-ink bg-ink px-2.5 py-1 font-mono text-[9px] font-semibold uppercase tracking-[0.14em] text-paper transition hover:border-signal hover:bg-signal"
              >
                Retry
              </button>
            </div>
          )}

          <div className={`mt-4 transition-opacity duration-200 ${loading ? "opacity-70" : ""}`}>
            {isMlp ? (
              <>
                <div className="hidden xl:block" data-mlp-graph>
                  <NeuralGraph inputs={inputs} structure={structure} trace={trace} />
                </div>
                <div className="xl:hidden" data-mlp-graph>
                  <MlpCompact
                    inputs={inputs}
                    structure={structure}
                    trace={trace}
                    heads={heads}
                    selOutput={selKey}
                    onSelectOutput={setSelOutput}
                  />
                </div>
                <div className="mt-3 flex flex-wrap items-start gap-x-5 gap-y-1.5 border-t border-ink/12 pt-2.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
                  <span className="flex items-center gap-1.5">
                    <span className="inline-block h-3 w-[2px] bg-glacier" aria-hidden="true" />
                    Positive weight (adds)
                  </span>
                  <span className="flex items-center gap-1.5">
                    <span className="inline-block h-3 w-[2px] bg-signal" aria-hidden="true" />
                    Negative weight (subtracts)
                  </span>
                  <span className="normal-case tracking-[0.02em]">
                    Thickness = |weight × activation| · circle opacity = ReLU activation now
                  </span>
                </div>
                <p className="mt-2 max-w-[98ch] text-[10.5px] leading-relaxed text-ink-mute">
                  Inputs are standardised (z) and passed through {arch.activation || "relu"} hidden layers
                  of {mlpHidden} neurons to {arch.n_outputs ?? 8} linear outputs; the hidden eighth output
                  predicts a count that is zero in every training run and is not drawn. Every weight is the
                  fitted value from the artifact; the hidden-to-hidden and hidden-to-output links drawn are
                  the ten–twelve strongest per neuron, because all{" "}
                  {Number(structure.n_weights || totals.weights || 0).toLocaleString("en-GB")} would be a
                  solid block. Trained on {structure.n_samples} full KangriNAV runs
                  {trainedLabel(structure.trained_at_utc) ? ` (artifact trained ${trainedLabel(structure.trained_at_utc)})` : ""}
                  , mean held-out R² {Number(structure.mean_heldout_r2).toFixed(3)} — lower than the boosted
                  trees, so it is shown for comparison and is not the selected surrogate (nor the valley
                  outlook, which is the full road-network run). Output values are clipped to the range
                  seen in training.
                </p>
              </>
            ) : (
              <>
                <div className="hidden xl:block">
                  <ModelGraph
                    inputs={inputs}
                    heads={heads}
                    trace={trace}
                    focusKey={focusKey}
                    onFocus={setFocusKey}
                    selOutput={selKey}
                    onSelectOutput={setSelOutput}
                  />
                </div>
                <div className="xl:hidden">
                  <CompactModel
                    inputs={inputs}
                    heads={heads}
                    trace={trace}
                    focusKey={focusKey}
                    onFocus={setFocusKey}
                    selOutput={selKey}
                    onSelectOutput={setSelOutput}
                  />
                </div>

                <div className="mt-3 flex flex-wrap items-start gap-x-5 gap-y-1.5 border-t border-ink/12 pt-2.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
                  <span className="flex items-center gap-1.5">
                    <span className="inline-block h-3 w-[2px] bg-ink" aria-hidden="true" />
                    Leaf above the line (adds)
                  </span>
                  <span className="flex items-center gap-1.5">
                    <span className="inline-block h-3 w-[2px] bg-signal" aria-hidden="true" />
                    Leaf below the line (subtracts)
                  </span>
                  <span className="normal-case tracking-[0.02em]">1 tick = 1 boosted tree, leaf value at this setting</span>
                </div>
                <p className="mt-2 max-w-[98ch] text-[10.5px] leading-relaxed text-ink-mute">
                  Each head is scaled to its own largest leaf at this setting. Baseline plus all leaf values is
                  the raw prediction; the number shown is that sum clipped to the range seen in training. The
                  model was fitted on {structure.n_samples} full KangriNAV runs
                  {trainedLabel(structure.trained_at_utc) ? ` (artifact trained ${trainedLabel(structure.trained_at_utc)})` : ""}
                  , mean held-out R² {Number(structure.mean_heldout_r2).toFixed(3)}. The hidden eighth head
                  predicts a count that is zero in every training run and is not shown.
                </p>
              </>
            )}

            {mlpCand && selectedCand && <CandidateTable trace={trace} heads={heads} />}
          </div>

          {/* response of the selected target to each lever, one at a time */}
          <div className="mt-5 border-t border-ink/15 pt-4">
            <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
              <div>
                <p className="kicker">Response · one lever at a time</p>
                <h4 className="mt-1 font-display text-[20px] font-semibold leading-tight tracking-[-0.01em] text-ink">
                  How the prediction responds right now
                </h4>
              </div>
              <div
                className="flex flex-wrap items-center gap-1"
                role="group"
                aria-label="Choose which output the response charts show"
              >
                {heads.map((h) => {
                  const on = h.key === selKey;
                  const m = HEAD_META[h.key] || { short: h.key };
                  return (
                    <button
                      key={h.key}
                      type="button"
                      onClick={() => setSelOutput(h.key)}
                      aria-pressed={on}
                      className={chipClass(on)}
                    >
                      {m.short}
                    </button>
                  );
                })}
              </div>
            </div>
            <p className="mt-2 max-w-[86ch] text-[11.5px] leading-relaxed text-ink-soft">
              <span className="font-semibold text-ink">{selMeta.label}</span>: each curve sweeps one lever
              from its minimum to its maximum with the other four held where you have them now, joining the{" "}
              {nPoints} points the surrogate returns. The red dot is the lever&apos;s current position; the
              blue curve and card mark the lever being traced above.
            </p>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
              {inputs.map((inp) => (
                <SweepChart
                  key={inp.key}
                  input={inp}
                  curve={curves[inp.key]}
                  targetKey={selKey}
                  current={params[inp.key]}
                  focused={focusKey === inp.key}
                />
              ))}
            </div>
            <p className="mt-2.5 max-w-[98ch] text-[10.5px] leading-relaxed text-ink-mute">
              Every point here is the fitted {isMlp ? "neural network" : "boosted-tree model"}&apos;s own
              output for your settings, computed when the panel last refreshed — not a stored or
              hand-drawn line. It shows how this {isMlp ? "fitted candidate" : "surrogate"} behaves around
              your levers, not what the weather will do
              {isMlp
                ? "; where a curve is flat, the neural network is insensitive to that lever at these settings."
                : "; where a curve is flat, the trees simply do not split on that lever at these settings."}
            </p>
          </div>
        </>
      )}
    </PanelShell>
  );
}
