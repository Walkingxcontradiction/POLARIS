import { useEffect, useMemo, useRef, useState } from "react";
import { postJson } from "./api.js";

/* ------------------------------------------------------------------ meta */

export const TARGET_META = {
  loading_snow_cm: { label: "Fresh snow · heaviest 24 h", short: "Fresh snow", unit: "cm", dec: 1, color: "#38bdf8" },
  valley_snow_cm: { label: "Snow at the valley floor", short: "Valley snow", unit: "cm", dec: 1, color: "#7dd3fc" },
  valley_rain_mm: { label: "Rain at the valley floor", short: "Valley rain", unit: "mm", dec: 1, color: "#34d399" },
  median_effective_min: { label: "Median journey to care", short: "Median to care", unit: "min", dec: 1, color: "#fbbf24" },
  p90_effective_min: { label: "Slowest tenth, journey to care", short: "Slowest 10%", unit: "min", dec: 1, color: "#fb923c" },
  n_over_2h: { label: "Settlements over 2 h from care", short: "Over 2 h", unit: "of 132", dec: 0, color: "#f43f5e" },
  n_losing_access: { label: "Settlements losing vehicle access", short: "Losing access", unit: "of 132", dec: 0, color: "#f0563a" },
};

/** Default half-width of the design box per lever (matches the backend). */
export const LEVER_BANDS = {
  precip_multiplier: 0.35,
  temperature_offset_c: 2.0,
  humidity_offset_pct: 8.0,
  duration_multiplier: 0.2,
  orographic_gradient_pct_per_km: 10.0,
};

export function fmtLever(key, v) {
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

const nf = (v, d = 2) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));
const pf = (v, d = 1) => (v == null || !Number.isFinite(Number(v)) ? "—" : `${(Number(v) * 100).toFixed(d)}%`);

const chipCls = (active) =>
  `rounded-full border px-2.5 py-1 font-mono text-[8.5px] font-medium uppercase tracking-[0.08em] transition ${
    active
      ? "border-glacier bg-glacier/20 text-white"
      : "border-white/12 text-ink-mute hover:border-white/35 hover:text-white"
  }`;

function Chips({ options, value, onChange, label }) {
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          onClick={() => onChange(o.id)}
          aria-pressed={value === o.id}
          className={chipCls(value === o.id)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function FormHead({ kicker, title, sub, tone = "text-[#c4b5fd]", right }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0 max-w-[78ch]">
        <p className={`kicker ${tone}`}>{kicker}</p>
        <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white sm:text-[24px]">
          {title}
        </h2>
        {sub && <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">{sub}</p>}
      </div>
      {right}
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

/* ------------------------------------------------------------- ensemble */

function EnsembleSection({ data, elapsedClient }) {
  const ens = data.ensemble;
  const targets = Object.entries(ens.targets);
  const exceedByTarget = useMemo(() => {
    const out = {};
    for (const e of ens.exceed) (out[e.target] ||= []).push(e);
    return out;
  }, [ens]);
  const methodLabel = { lhs: "Latin hypercube", mc: "Crude Monte Carlo", halton: "Scrambled Halton" }[data.method] || data.method;

  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-stress-ensemble>
      <FormHead
        kicker="Bulk scenarios · Monte Carlo ensemble"
        title="What if the storm lands anywhere in this box?"
        tone="text-glacier"
        sub={
          <>
            Every ensemble run is the fitted surrogate evaluated at one lever combination drawn from the
            design box: each lever between the base and the box edge shown below, sampled with{" "}
            <strong className="font-semibold text-ink">{methodLabel}</strong>. {data.n.toLocaleString()} runs,
            seed {data.seed}, {data.elapsed_ms} ms server time. The box is a design choice around your storm
            settings — the probabilities are the model&apos;s, not the weather&apos;s.
          </>
        }
        right={
          <div className="text-right font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.1em] text-ink-mute">
            <p>{data.n.toLocaleString()} runs · {data.model.family}</p>
            <p>{elapsedClient ? `round trip ${elapsedClient} ms` : ""}</p>
          </div>
        }
      />

      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">
        <div className="min-w-0 overflow-x-auto rounded-[10px] border border-white/10 bg-[#0a1220]/70">
          <table className="data-table w-full min-w-[540px] border-collapse text-left font-mono text-[10px]">
            <caption className="sr-only">Ensemble quantiles by outcome</caption>
            <thead>
              <tr className="border-b border-white/10 text-[8px] uppercase tracking-[0.12em] text-ink-mute">
                <th className="px-3 py-2 font-medium">Outcome</th>
                <th className="px-2 py-2 text-right font-medium">Mean</th>
                <th className="px-2 py-2 text-right font-medium">SD</th>
                <th className="px-2 py-2 text-right font-medium">p05</th>
                <th className="px-2 py-2 text-right font-medium">p50</th>
                <th className="px-2 py-2 text-right font-medium">p95</th>
                <th className="px-2 py-2 text-right font-medium">Base</th>
              </tr>
            </thead>
            <tbody>
              {targets.map(([k, v]) => {
                const meta = TARGET_META[k] || { short: v.label, unit: "", dec: 1 };
                const bp = data.base_prediction?.[k];
                return (
                  <tr key={k} className="border-b border-white/[0.06] last:border-0">
                    <td className="px-3 py-1.5">
                      <span className="inline-flex items-center gap-1.5 text-ink-soft">
                        <span className="inline-block h-2 w-2 shrink-0 rounded-sm" style={{ background: meta.color }} aria-hidden="true" />
                        {meta.short}
                        <span className="text-[8px] uppercase tracking-[0.08em] text-ink-mute">{meta.unit}</span>
                      </span>
                    </td>
                    <td className="px-2 py-1.5 text-right font-semibold text-white">{nf(v.mean, meta.dec)}</td>
                    <td className="px-2 py-1.5 text-right text-ink-soft">{nf(v.sd, meta.dec)}</td>
                    <td className="px-2 py-1.5 text-right text-ink-soft">{nf(v.q05, meta.dec)}</td>
                    <td className="px-2 py-1.5 text-right text-ink-soft">{nf(v.q50, meta.dec)}</td>
                    <td className="px-2 py-1.5 text-right text-ink-soft">{nf(v.q95, meta.dec)}</td>
                    <td className="px-2 py-1.5 text-right text-ink-mute">{nf(bp, meta.dec)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="min-w-0">
          <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-ink-mute">Design box · lever range sampled</p>
          <div className="mt-2 space-y-1.5">
            {Object.entries(data.box).map(([k, b]) => (
              <div key={k} className="rounded-[8px] border border-white/10 bg-white/[0.03] px-2.5 py-1.5">
                <div className="flex items-baseline justify-between gap-2 font-mono text-[9.5px]">
                  <span className="text-ink-soft">{k.replace(/_/g, " ")}</span>
                  <span className="text-white">
                    {fmtLever(k, b.lo)} <span className="text-ink-mute">→</span> {fmtLever(k, b.hi)}
                  </span>
                </div>
                <p className="mt-0.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
                  base {fmtLever(k, b.base)} · ±{b.band} · trained {fmtLever(k, b.min)}–{fmtLever(k, b.max)}
                </p>
              </div>
            ))}
          </div>
          <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            A band of 0 pins that lever. Box edges are clipped to the surrogate&apos;s trained range.
          </p>
        </div>
      </div>

      <div className="mt-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-ink-soft">
            Exceedance probability · P(outcome ≥ threshold) with 95 % Wilson interval
          </h3>
          <span className="font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">click a bar row for the count</span>
        </div>
        <div className="mt-2 grid gap-x-5 gap-y-1.5 lg:grid-cols-2">
          {Object.entries(exceedByTarget).map(([k, rows]) => {
            const meta = TARGET_META[k] || { short: k, unit: "", dec: 1, color: "#7dd3fc" };
            return (
              <div key={k} className="min-w-0">
                <p className="font-mono text-[8.5px] uppercase tracking-[0.12em] text-ink-mute">{meta.short}</p>
                {rows.map((e) => {
                  const lo = e.ci[0];
                  const hi = e.ci[1];
                  return (
                    <div
                      key={`${e.target}-${e.threshold}`}
                      className="mt-1 grid grid-cols-[76px_minmax(0,1fr)_104px] items-center gap-2 font-mono text-[9.5px]"
                      title={`${e.count} of ${data.n.toLocaleString()} runs at or above ${e.threshold} ${meta.unit === "of 132" ? "settlements" : meta.unit}`}
                    >
                      <span className="text-right text-ink-soft">
                        ≥ {nf(e.threshold, meta.dec)} <span className="text-ink-mute">{meta.unit === "of 132" ? "" : meta.unit}</span>
                      </span>
                      <span className="relative h-[14px] overflow-hidden rounded-sm bg-white/[0.06]">
                        <span
                          className="absolute inset-y-0 left-0 rounded-sm"
                          style={{ width: `${Math.max(0, Math.min(100, e.p * 100))}%`, background: `${meta.color}aa` }}
                        />
                        <span
                          className="absolute inset-y-0 border-x border-white/60"
                          style={{ left: `${Math.max(0, Math.min(100, lo * 100))}%`, width: `${Math.max(0.5, Math.min(100, hi * 100) - Math.max(0, Math.min(100, lo * 100)))}%` }}
                        />
                      </span>
                      <span className="whitespace-nowrap text-right">
                        <span className="font-semibold text-white">{pf(e.p, 1)}</span>
                        <span className="ml-1 text-[8px] text-ink-mute">[{pf(lo, 1)}, {pf(hi, 1)}]</span>
                      </span>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
        <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
          Bar = share of ensemble runs at or above the threshold; bracket = 95 % Wilson score interval on that share.
          Wilson intervals stay honest when the count is 0 or all runs.
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------- sensitivity */

function barRow(label, s1, st, color) {
  return (
    <div className="grid grid-cols-[112px_minmax(0,1fr)_40px_40px] items-center gap-2 font-mono text-[9px]" key={label}>
      <span className="truncate text-ink-soft" title={label}>{label}</span>
      <span className="relative h-[16px] rounded-sm bg-white/[0.05]">
        <span className="absolute inset-y-0 left-0 rounded-sm bg-glacier/50" style={{ width: `${Math.max(0, Math.min(100, s1 * 100))}%` }} />
        <span className="absolute inset-y-0 left-0 rounded-sm border-r-2 border-violet" style={{ width: `${Math.max(1, Math.min(100, st * 100))}%`, background: "transparent" }} />
      </span>
      <span className="text-right font-semibold text-white" title="first-order index S1">{nf(s1, 2)}</span>
      <span className="text-right text-[#c4b5fd]" title="total-effect index ST">{nf(st, 2)}</span>
    </div>
  );
}

function SensitivitySection({ data, specs }) {
  const outputs = Object.entries(data.sobol.outputs);
  const [outKey, setOutKey] = useState(outputs[0]?.[0] || "");
  useEffect(() => {
    if (!outputs.some(([k]) => k === outKey)) setOutKey(outputs[0]?.[0] || "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);
  const active = data.sobol.outputs[outKey] || outputs[0]?.[1];
  const order = data.sobol.design ? Object.keys(active?.st || {}) : [];
  const sorted = [...order].sort((a, b) => (active.st[b] || 0) - (active.st[a] || 0));
  const prcc = data.prcc?.outputs?.[outKey] || {};

  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-stress-sobol>
      <FormHead
        kicker="Variance-based sensitivity · Saltelli / Jansen Sobol indices"
        title="Which lever actually drives the risk?"
        tone="text-glacier"
        sub={
          <>
            The ensemble is decomposed into the share of each output&apos;s variance that each lever explains.
            <strong className="font-semibold text-ink"> S1</strong> is that lever alone;{" "}
            <strong className="font-semibold text-ink">ST</strong> adds up everything it interacts with. A lever
            with a large ST but small S1 only matters in combination with another. Base sample N = {data.sobol.N},{" "}
            {data.sobol.N} × 2 + {order.length} × {data.sobol.N} = {(data.sobol.N * (order.length + 2)).toLocaleString()} surrogate
            evaluations. Partial rank correlation (PRCC) is shown alongside as a signed, rank-based check.
          </>
        }
      />

      <div className="mt-3">
        <Chips
          label="Output for sensitivity indices"
          value={outKey}
          onChange={setOutKey}
          options={outputs.map(([k, v]) => ({ id: k, label: (TARGET_META[k]?.short || v.label) }))}
        />
      </div>

      {active && (
        <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,0.75fr)]">
          <div className="min-w-0 rounded-[10px] border border-white/10 bg-[#0a1220]/70 px-3 py-3">
            <div className="grid grid-cols-[112px_minmax(0,1fr)_40px_40px] gap-2 border-b border-white/10 pb-1.5 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
              <span>Lever</span>
              <span className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1"><span className="inline-block h-2 w-3 rounded-sm bg-glacier/50" aria-hidden="true" /> S1</span>
                <span className="inline-flex items-center gap-1"><span className="inline-block h-2 w-3 border-r-2 border-violet bg-white/[0.05]" aria-hidden="true" /> ST</span>
              </span>
              <span className="text-right">S1</span>
              <span className="text-right">ST</span>
            </div>
            <div className="mt-2 space-y-1.5">
              {sorted.map((f) => barRow(specs[f]?.label || f, Number(active.s1[f] || 0), Number(active.st[f] || 0)))}
            </div>
            <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
              ΣS1 = {nf(active.sum_s1, 2)} · ΣST = {nf(active.sum_st, 2)} · ensemble variance {nf(active.variance, 1)}.
              Indices are clipped to [0, 1]; Monte Carlo noise can push ΣST slightly above 1.
            </p>
          </div>

          <div className="min-w-0 overflow-x-auto rounded-[10px] border border-white/10 bg-[#0a1220]/70">
            <table className="data-table w-full min-w-[320px] border-collapse text-left font-mono text-[9.5px]">
              <caption className="sr-only">Partial rank correlation coefficients</caption>
              <thead>
                <tr className="border-b border-white/10 text-[8px] uppercase tracking-[0.12em] text-ink-mute">
                  <th className="px-2.5 py-2 font-medium">PRCC</th>
                  {outputs.map(([k, v]) => (
                    <th key={k} className="px-2 py-2 text-right font-medium" title={v.label}>
                      {TARGET_META[k]?.short || k}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {order.map((f) => (
                  <tr key={f} className="border-b border-white/[0.06] last:border-0">
                    <td className="px-2.5 py-1.5 text-ink-soft">{specs[f]?.label || f}</td>
                    {outputs.map(([k]) => {
                      const v = Number(data.prcc?.outputs?.[k]?.[f] ?? 0);
                      return (
                        <td key={k} className="px-2 py-1.5 text-right">
                          <span className={v > 0.05 ? "text-[#9ed9ff]" : v < -0.05 ? "text-[#ffb3a3]" : "text-ink-mute"}>
                            {v > 0 ? "+" : ""}{nf(v, 2)}
                          </span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="px-2.5 pb-2 pt-1 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
              {data.prcc?.note}
            </p>
          </div>
        </div>
      )}
    </section>
  );
}

/* --------------------------------------------------------------- GEV tail */

function GevSection({ data }) {
  const outputs = Object.entries(data.gev.outputs || {});
  const [key, setKey] = useState(outputs[0]?.[0] || "");
  useEffect(() => {
    if (!outputs.some(([k]) => k === key)) setKey(outputs[0]?.[0] || "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);
  const g = data.gev.outputs[key] || outputs[0]?.[1];
  if (!g) return null;
  const meta = TARGET_META[key] || { short: g.label, unit: "", dec: 1 };
  const periods = data.gev.return_periods || Object.keys(g.return_levels);

  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-stress-gev>
      <FormHead
        kicker="Extreme-value tail · GEV fitted by L-moments"
        title="How bad could the worst run get?"
        tone="text-[#c4b5fd]"
        sub={
          <>
            A generalised extreme-value distribution is fitted to the ensemble by probability-weighted-moment
            ratios (Hosking, Wallis &amp; Wood 1985) and return levels are read off the fitted curve with a 95 %
            bootstrap interval from {data.gev.bootstrap} resamples. This is the tail of the model&apos;s own
            design-box ensemble, not a weather or climate return period; the surrogate clips at its training
            bounds, so a point mass at the cap is possible and levels past it are extrapolation.
          </>
        }
      />
      <div className="mt-3">
        <Chips label="Output for the GEV fit" value={key} onChange={setKey} options={outputs.map(([k, v]) => ({ id: k, label: TARGET_META[k]?.short || v.label }))} />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.15fr)]">
        <div className="min-w-0 space-y-2">
          <dl className="grid grid-cols-3 gap-2">
            {[
              { t: "Shape ξ", v: nf(g.shape, 3), note: g.shape_ci ? `95 % CI ${nf(g.shape_ci[0], 2)} … ${nf(g.shape_ci[1], 2)}` : "ξ < 0 = bounded upper tail" },
              { t: "Location μ", v: nf(g.loc, 2), note: meta.unit },
              { t: "Scale σ", v: nf(g.scale, 2), note: meta.unit },
            ].map((c) => (
              <div key={c.t} className="rounded-[9px] border border-white/10 bg-white/[0.035] px-3 py-2.5">
                <dt className="font-mono text-[8px] uppercase tracking-[0.12em] text-ink-mute">{c.t}</dt>
                <dd className="mt-1 font-display text-[24px] font-semibold leading-none text-ink">{c.v}</dd>
                <dd className="mt-1 font-mono text-[8px] uppercase leading-snug tracking-[0.06em] text-ink-mute">{c.note}</dd>
              </div>
            ))}
          </dl>
          <div className="overflow-x-auto rounded-[10px] border border-white/10 bg-[#0a1220]/70">
            <table className="data-table w-full min-w-[300px] border-collapse text-left font-mono text-[10px]">
              <caption className="sr-only">GEV return levels with bootstrap 95 percent interval</caption>
              <thead>
                <tr className="border-b border-white/10 text-[8px] uppercase tracking-[0.12em] text-ink-mute">
                  <th className="px-3 py-2 font-medium">Return period T</th>
                  <th className="px-2 py-2 text-right font-medium">Level ({meta.unit === "of 132" ? "settlements" : meta.unit})</th>
                  <th className="px-3 py-2 text-right font-medium">95 % bootstrap CI</th>
                </tr>
              </thead>
              <tbody>
                {periods.map((T) => {
                  const r = g.return_levels[String(T)] || {};
                  return (
                    <tr key={T} className="border-b border-white/[0.06] last:border-0">
                      <td className="px-3 py-1.5 text-ink-soft">1 in {T}</td>
                      <td className="px-2 py-1.5 text-right font-semibold text-white">{nf(r.value, meta.dec)}</td>
                      <td className="px-3 py-1.5 text-right text-ink-soft">
                        {r.lo != null && r.hi != null ? `${nf(r.lo, meta.dec)} … ${nf(r.hi, meta.dec)}` : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="min-w-0 overflow-x-auto rounded-[10px] border border-white/10 bg-[#0a1220]/70">
          <table className="data-table w-full min-w-[360px] border-collapse text-left font-mono text-[10px]">
            <caption className="sr-only">Empirical exceedance versus GEV-fitted exceedance</caption>
            <thead>
              <tr className="border-b border-white/10 text-[8px] uppercase tracking-[0.12em] text-ink-mute">
                <th className="px-3 py-2 font-medium">Threshold ≥</th>
                <th className="px-2 py-2 text-right font-medium">Ensemble share</th>
                <th className="px-2 py-2 text-right font-medium">GEV-fitted</th>
                <th className="px-3 py-2 text-right font-medium">Wilson 95 % CI</th>
              </tr>
            </thead>
            <tbody>
              {(g.p_exceed || []).map((e) => {
                const ex = (data.ensemble.exceed || []).find((x) => x.target === key && Math.abs(x.threshold - e.threshold) < 1e-6);
                return (
                  <tr key={e.threshold} className="border-b border-white/[0.06] last:border-0">
                    <td className="px-3 py-1.5 text-ink-soft">{nf(e.threshold, meta.dec)} <span className="text-ink-mute">{meta.unit === "of 132" ? "" : meta.unit}</span></td>
                    <td className="px-2 py-1.5 text-right font-semibold text-white">{pf(e.empirical, 2)}</td>
                    <td className="px-2 py-1.5 text-right text-[#c4b5fd]">{pf(e.fitted, 2)}</td>
                    <td className="px-3 py-1.5 text-right text-ink-mute">{ex ? `[${pf(ex.ci[0], 1)}, ${pf(ex.ci[1], 1)}]` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="px-3 pb-2 pt-1 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            Fitted values come from the parametric GEV CDF; large gaps to the ensemble share mean the tail is not
            well described by that fit (often because the surrogate clips at a bound).
          </p>
        </div>
      </div>
    </section>
  );
}

/* ----------------------------------------------------------- reliability */

function ReliabilitySection({ data, specs, features }) {
  const states = data.reliability.states || [];
  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-stress-reliability>
      <FormHead
        kicker="Reliability index · β = −Φ⁻¹(P_fail)"
        title="How close is the system to the edge?"
        tone="text-signal"
        sub={
          <>
            Each limit state is a line the outcome must not cross. The reliability index turns the ensemble&apos;s
            failure probability into standard deviations from the mean: β = 0 is a 50 % chance, 1 is about 16 %,
            2 about 2.3 %. The interval is a 95 % Wilson interval on P_fail mapped through the same inverse normal.
            The design point is the failing scenario closest to your storm settings in standard-normal
            coordinates — the most probable way this fails — and its importance vector shows which levers it
            pushes (the direction of failure).
          </>
        }
      />
      <div className="mt-4 grid gap-3 lg:grid-cols-3">
        {states.map((st) => {
          const dp = st.design_point;
          const T = TARGET_META[st.target] || { short: st.target, unit: "", dec: 1, color: "#f0563a" };
          return (
            <div key={st.id} className="min-w-0 rounded-[10px] border border-white/10 bg-[#0a1220]/70 px-3.5 py-3" data-state-card={st.id}>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-ink-soft">{st.label}</p>
                  <p className="mt-0.5 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
                    {T.short} ≥ {nf(st.limit, T.dec)} {st.unit}
                  </p>
                </div>
                <span className={`rounded-full border px-1.5 py-0.5 font-mono text-[7.5px] font-semibold uppercase tracking-[0.1em] ${st.beta != null && st.beta < 1.5 ? "border-signal/60 text-[#ffb3a3]" : "border-white/15 text-ink-mute"}`}>
                  {st.beta == null ? "beyond sample" : `β ${nf(st.beta, 2)}`}
                </span>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2">
                <div>
                  <p className="font-mono text-[8px] uppercase tracking-[0.12em] text-ink-mute">P(fail)</p>
                  <p className="mt-1 font-display text-[30px] font-semibold leading-none tracking-[-0.02em] text-ink">{pf(st.p_fail, 2)}</p>
                  <p className="mt-1 font-mono text-[8px] text-ink-mute">95 % CI {pf(st.ci[0], 1)} … {pf(st.ci[1], 1)}</p>
                </div>
                <div>
                  <p className="font-mono text-[8px] uppercase tracking-[0.12em] text-ink-mute">Reliability β</p>
                  <p className="mt-1 font-display text-[30px] font-semibold leading-none tracking-[-0.02em] text-ink">{st.beta == null ? "—" : nf(st.beta, 2)}</p>
                  <p className="mt-1 font-mono text-[8px] text-ink-mute">
                    {st.beta_ci?.[0] != null && st.beta_ci?.[1] != null ? `95 % CI ${nf(st.beta_ci[0], 2)} … ${nf(st.beta_ci[1], 2)}` : `${st.count} of ${data.n.toLocaleString()} runs`}
                  </p>
                </div>
              </div>

              {dp ? (
                <div className="mt-3 border-t border-white/10 pt-2.5">
                  <p className="font-mono text-[8px] uppercase tracking-[0.12em] text-ink-mute">
                    Design point · ‖z‖ = {nf(dp.norm, 2)} · α vector
                  </p>
                  <div className="mt-1.5 space-y-1">
                    {features.map((f) => {
                      const al = Number(dp.importance?.[f] ?? 0);
                      const w = Math.min(100, Math.abs(al) * 100);
                      return (
                        <div key={f} className="grid grid-cols-[104px_minmax(0,1fr)_44px] items-center gap-1.5 font-mono text-[8.5px]">
                          <span className="truncate text-ink-soft" title={specs[f]?.label || f}>{specs[f]?.label || f}</span>
                          <span className="relative h-[7px] rounded-sm bg-white/[0.05]">
                            <span
                              className="absolute inset-y-0 rounded-sm"
                              style={{
                                width: `${Math.max(1, w)}%`,
                                left: al >= 0 ? "0%" : undefined,
                                right: al < 0 ? "0%" : undefined,
                                background: al >= 0 ? "#f0563aaa" : "#38bdf8aa",
                              }}
                            />
                          </span>
                          <span className="text-right text-ink-soft">{al >= 0 ? "+" : "−"}{nf(Math.abs(al), 2)}</span>
                        </div>
                      );
                    })}
                  </div>
                  <p className="mt-1.5 font-mono text-[8px] leading-relaxed tracking-[0.04em] text-ink-mute">
                    Failing scenario: {features.map((f) => `${fmtLever(f, dp.levers[f])}`).join(" · ")}
                  </p>
                </div>
              ) : (
                <p className="mt-3 border-t border-white/10 pt-2.5 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
                  No run in this ensemble reached the limit state ({st.count} of {data.n.toLocaleString()}). Widen the
                  box or raise the sample count to probe it.
                </p>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/* ----------------------------------------------------------- fragility */

function FragilityChart({ xs, ps, lo, hi, color, stateLabel, onPickLever, features, specs, lever }) {
  const W = 560;
  const H = 190;
  const L = 34;
  const R = 12;
  const T = 12;
  const B = 30;
  const x0 = xs[0];
  const x1 = xs[xs.length - 1];
  const sx = (x) => L + ((x - x0) / (x1 - x0 || 1)) * (W - L - R);
  const sy = (p) => T + (1 - Math.max(0, Math.min(1, p))) * (H - T - B);
  const line = xs.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(1)},${sy(ps[i]).toFixed(1)}`).join(" ");
  const band =
    xs.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(1)},${sy(hi[i]).toFixed(1)}`).join(" ") +
    " " +
    xs.map((x, i) => `L${sx(xs[xs.length - 1 - i]).toFixed(1)},${sy(lo[xs.length - 1 - i]).toFixed(1)}`).join(" ") +
    " Z";
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-ink-soft">
          P({stateLabel}) against {specs[lever]?.label || lever}
        </p>
        <div className="flex flex-wrap gap-1.5">
          {features.map((f) => (
            <button key={f} type="button" onClick={() => onPickLever(f)} className={chipCls(lever === f)}>
              {specs[f]?.label?.split(" ").slice(0, 2).join(" ") || f}
            </button>
          ))}
        </div>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-1.5 h-auto w-full" role="img" aria-label={`Fragility curve: probability of ${stateLabel} against ${lever}`}>
        {[0, 0.25, 0.5, 0.75, 1].map((g) => (
          <g key={g}>
            <line x1={L} x2={W - R} y1={sy(g)} y2={sy(g)} stroke="rgba(255,255,255,0.08)" strokeWidth="1" />
            <text x={L - 5} y={sy(g) + 3} textAnchor="end" fontSize="8" fill="#8b9cb5" fontFamily="IBM Plex Mono, monospace">
              {Math.round(g * 100)}%
            </text>
          </g>
        ))}
        <path d={band} fill={`${color}33`} />
        <path d={line} fill="none" stroke={color} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
        {ps.map((p, i) => (
          <circle key={i} cx={sx(xs[i])} cy={sy(p)} r="2.6" fill="#0b1220" stroke={color} strokeWidth="1.6" />
        ))}
        <text x={L} y={H - 8} fontSize="8" fill="#8b9cb5" fontFamily="IBM Plex Mono, monospace">
          {fmtLever(lever, x0)}
        </text>
        <text x={W - R} y={H - 8} textAnchor="end" fontSize="8" fill="#8b9cb5" fontFamily="IBM Plex Mono, monospace">
          {fmtLever(lever, x1)}
        </text>
      </svg>
    </div>
  );
}

function FragilitySection({ data, specs, features, fragLever, onFragLever }) {
  const [stateId, setStateId] = useState(data.states[0]?.id || "");
  useEffect(() => {
    if (!data.states.some((s) => s.id === stateId)) setStateId(data.states[0]?.id || "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);
  const st = data.states.find((s) => s.id === stateId) || data.states[0];
  const fr = data.fragility;
  const fs = fr?.states?.[st?.id];
  const meta = TARGET_META[st?.target] || { color: "#f0563a", unit: "" };
  if (!st || !fs) return null;
  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-stress-fragility>
      <FormHead
        kicker="Fragility curve · P(limit state | one lever swept)"
        title="Where does one lever tip the valley over?"
        tone="text-signal"
        sub={
          <>
            The swept lever is pinned at each point on its trained range while the other levers are scattered
            over your design box by Latin hypercube ({fr.n_per_point} samples per point). Plotted is the share of
            runs at or over the limit state, with a 95 % Wilson interval band. The 10 / 50 / 90 % crossings are
            interpolated between points. Sweeping lever:{" "}
            <strong className="font-semibold text-ink">{specs[fragLever]?.label || fragLever}</strong>.
          </>
        }
      />
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <Chips
          label="Limit state for the fragility curve"
          value={stateId}
          onChange={setStateId}
          options={data.states.map((s) => ({ id: s.id, label: s.label }))}
        />
        <label className="flex items-center gap-2 font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">
          Sweep
          <select
            value={fragLever}
            onChange={(e) => onFragLever(e.target.value)}
            className="rounded-md border border-white/15 bg-[#0a1220] px-2 py-1 font-mono text-[9px] text-ink focus:border-glacier focus:outline-none"
            aria-label="Lever swept by the fragility curve"
          >
            {features.map((f) => (
              <option key={f} value={f}>{specs[f]?.label || f}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="mt-3 grid gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,0.65fr)] lg:items-center">
        <div className="rounded-[10px] border border-white/10 bg-[#0a1220]/70 px-3 pb-2 pt-3">
          <FragilityChart
            xs={fr.x}
            ps={fs.p}
            lo={fs.ci_lo}
            hi={fs.ci_hi}
            color={meta.color}
            stateLabel={`${st.label.toLowerCase()} (${TARGET_META[st.target]?.short || st.target} ≥ ${nf(st.limit, 0)})`}
            onPickLever={onFragLever}
            features={features}
            specs={specs}
            lever={fr.lever}
          />
        </div>
        <div className="min-w-0 space-y-2">
          <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-ink-mute">Crossings of P(fail)</p>
          {[
            { k: "0.1", t: "10 % chance", col: "text-ink-soft" },
            { k: "0.5", t: "Median · 50 %", col: "text-white" },
            { k: "0.9", t: "90 % chance", col: "text-[#ffb3a3]" },
          ].map((c) => (
            <div key={c.k} className="flex items-baseline justify-between gap-2 rounded-[8px] border border-white/10 bg-white/[0.03] px-3 py-2">
              <span className="font-mono text-[9px] uppercase tracking-[0.1em] text-ink-mute">{c.t}</span>
              <span className={`font-display text-[20px] font-semibold ${c.col}`}>
                {fs.crossing?.[c.k] != null ? fmtLever(fr.lever, fs.crossing[c.k]) : "not in range"}
              </span>
            </div>
          ))}
          <p className="font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            {fr.note}
          </p>
        </div>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------- matrix */

function MatrixSection({ data, specs, features }) {
  const m = data.matrix;
  const states = data.states || [];
  const metrics = [
    ...states.map((s) => ({ id: `p_${s.id}`, label: `P(${s.label})`, kind: "p" })),
    { id: "loading", label: "Fresh snow", kind: "v" },
    { id: "p90", label: "Slowest 10%", kind: "v" },
    { id: "access", label: "Losing access", kind: "v" },
  ];
  const [metric, setMetric] = useState(metrics[0]?.id || "loading");
  useEffect(() => {
    if (!metrics.some((x) => x.id === metric)) setMetric(metrics[0]?.id || "loading");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);
  const mk = metrics.find((x) => x.id === metric) || metrics[0];
  const cells = m.cells || [];
  const vals = cells.map((c) => Number(c[metric] ?? 0));
  const maxV = Math.max(...vals, mk?.kind === "p" ? 1 : 1e-9);
  const rows = [...Array(m.ny).keys()].reverse();

  const cellColor = (c) => {
    const v = Number(c[metric] ?? 0) / (mk?.kind === "p" ? 1 : maxV);
    if (mk?.kind === "p") {
      const a = Math.max(0, Math.min(1, v));
      return { background: `rgba(240,86,58,${0.08 + a * 0.72})`, color: a > 0.55 ? "#fff" : "#ffd9cf" };
    }
    const a = Math.max(0, Math.min(1, v));
    return { background: `rgba(56,189,248,${0.06 + a * 0.62})`, color: a > 0.55 ? "#fff" : "#cfe6ff" };
  };
  const fmtCell = (v) => {
    if (v == null) return "—";
    if (mk?.kind === "p") return Number(v) >= 0.995 ? "1" : Number(v) <= 0.004 ? "0" : Number(v).toFixed(2);
    return Number(v).toFixed(Number(v) >= 100 ? 0 : 1);
  };

  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-stress-matrix>
      <FormHead
        kicker="Critical-scenario matrix · two levers swept, rest of the box scattered"
        title="Where is the cliff edge on the map of storms?"
        tone="text-glacier"
        sub={
          <>
            {specs[m.x_lever]?.label || m.x_lever} runs across the columns and{" "}
            {specs[m.y_lever]?.label || m.y_lever} up the rows, between the edges of your design box. Inside
            every cell the other {Math.max(0, features.length - 2)} lever{features.length - 2 === 1 ? " is" : "s are"}{" "}
            scattered over the box by Latin hypercube ({m.inner} samples per cell). Cells are coloured by the
            metric chosen below; values are the cell mean for continuous outcomes and the share of runs at or
            over the limit state for P(...) metrics.
          </>
        }
      />
      <div className="mt-3">
        <Chips label="Matrix colour metric" value={metric} onChange={setMetric} options={metrics.map((x) => ({ id: x.id, label: x.label }))} />
      </div>

      <div className="mt-4 overflow-x-auto">
        <div className="min-w-[560px]">
          <div className="flex gap-1.5">
            <div className="w-[92px] shrink-0" />
            <div className="grid flex-1 gap-1" style={{ gridTemplateColumns: `repeat(${m.nx}, minmax(0, 1fr))` }}>
              {m.x.map((x, i) => (
                <span key={i} className="text-center font-mono text-[8px] text-ink-mute">{fmtLever(m.x_lever, x)}</span>
              ))}
            </div>
          </div>
          <div className="mt-1 space-y-1">
            {rows.map((iy) => (
              <div key={iy} className="flex items-center gap-1.5">
                <span className="w-[92px] shrink-0 text-right font-mono text-[8px] text-ink-mute">
                  {fmtLever(m.y_lever, m.y[iy])}
                </span>
                <div className="grid flex-1 gap-1" style={{ gridTemplateColumns: `repeat(${m.nx}, minmax(0, 1fr))` }}>
                  {[...Array(m.nx).keys()].map((ix) => {
                    const c = cells.find((cc) => cc.ix === ix && cc.iy === iy);
                    if (!c) return <span key={ix} className="h-8 rounded-sm bg-white/[0.04]" />;
                    return (
                      <span
                        key={ix}
                        title={`${specs[m.x_lever]?.label || m.x_lever} ${fmtLever(m.x_lever, c.x)} · ${specs[m.y_lever]?.label || m.y_lever} ${fmtLever(m.y_lever, c.y)} · fresh snow ${nf(c.loading, 1)} cm · slowest tenth ${nf(c.p90, 1)} min · losing access ${nf(c.access, 1)} of 132`}
                        className="flex h-8 items-center justify-center rounded-sm font-mono text-[8.5px] font-semibold tabular-nums"
                        style={cellColor(c)}
                      >
                        {fmtCell(c[metric])}
                      </span>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute" style={{ paddingLeft: 98 }}>
            <span>← {specs[m.x_lever]?.label || m.x_lever} →</span>
            <span>{specs[m.y_lever]?.label || m.y_lever} ↑ · box edges from your levers ± box width</span>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ----------------------------------------------------------------- CSV */

function buildCsv(data, specs) {
  const rows = [];
  const put = (cells) => rows.push(cells.map((c) => {
    const s = c == null ? "" : String(c);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }).join(","));
  put(["KangriLAB stress test of the fitted surrogate - design-box statistics, not weather probabilities"]);
  put(["generated", new Date().toISOString()]);
  put(["model", data.model.family, "selected", data.model.selected, "heldout_mean_r2", data.model.mean_heldout_r2]);
  put(["n_runs", data.n, "sampler", data.method, "seed", data.seed, "server_ms", data.elapsed_ms]);
  put([]);
  put(["section", "design_box"]);
  put(["lever", "lo", "base", "hi", "band", "trained_min", "trained_max"]);
  for (const f of Object.keys(data.box)) put([f, data.box[f].lo, data.box[f].base, data.box[f].hi, data.box[f].band, data.box[f].min, data.box[f].max]);
  put([]);
  put(["section", "ensemble_summary"]);
  put(["target", "mean", "sd", "min", "q05", "q25", "q50", "q75", "q95", "max", "base_prediction"]);
  for (const [k, v] of Object.entries(data.ensemble.targets)) put([k, v.mean, v.sd, v.min, v.q05, v.q25, v.q50, v.q75, v.q95, v.max, data.base_prediction?.[k]]);
  put([]);
  put(["section", "exceedance_wilson95"]);
  put(["target", "threshold", "count", "p", "ci_lo", "ci_hi"]);
  for (const e of data.ensemble.exceed) put([e.target, e.threshold, e.count, e.p, e.ci[0], e.ci[1]]);
  put([]);
  put(["section", "sobol_indices", `N=${data.sobol.N}`, `sum_s1=`, `sum_st=`]);
  put(["output", "lever", "S1", "ST", "PRCC"]);
  for (const [k, v] of Object.entries(data.sobol.outputs)) {
    for (const f of Object.keys(v.s1)) put([k, f, v.s1[f], v.st[f], data.prcc?.outputs?.[k]?.[f] ?? ""]);
  }
  put([]);
  put(["section", "gev_return_levels", data.gev.method, "bootstrap", data.gev.bootstrap]);
  for (const [k, v] of Object.entries(data.gev.outputs)) {
    put(["output", k, "shape", v.shape, "shape_ci_lo", v.shape_ci?.[0] ?? "", "shape_ci_hi", v.shape_ci?.[1] ?? "", "loc", v.loc, "scale", v.scale]);
    put(["return_period", "value", "boot_ci_lo", "boot_ci_hi"]);
    for (const T of Object.keys(v.return_levels)) put([T, v.return_levels[T].value, v.return_levels[T].lo ?? "", v.return_levels[T].hi ?? ""]);
    for (const p of v.p_exceed || []) put(["p_exceed", p.threshold, "empirical", p.empirical, "fitted", p.fitted]);
  }
  put([]);
  put(["section", "reliability_index"]);
  put(["state", "target", "limit", "count", "p_fail", "ci_lo", "ci_hi", "beta", "beta_lo", "beta_hi", "design_norm"]);
  for (const st of data.reliability.states) put([st.id, st.target, st.limit, st.count, st.p_fail, st.ci[0], st.ci[1], st.beta ?? "", st.beta_ci?.[0] ?? "", st.beta_ci?.[1] ?? "", st.design_point?.norm ?? ""]);
  for (const st of data.reliability.states) {
    if (!st.design_point) continue;
    for (const f of Object.keys(st.design_point.levers)) put(["design_point", st.id, f, "value", st.design_point.levers[f], "importance", st.design_point.importance?.[f] ?? ""]);
  }
  put([]);
  put(["section", "fragility", "lever", data.fragility.lever, "n_per_point", data.fragility.n_per_point]);
  for (const [sid, fs] of Object.entries(data.fragility.states || {})) {
    put(["state", sid, "crossing_10", fs.crossing?.["0.1"] ?? "", "crossing_50", fs.crossing?.["0.5"] ?? "", "crossing_90", fs.crossing?.["0.9"] ?? ""]);
    put(["x", "p_fail", "ci_lo", "ci_hi", "loading_mean", "p90_mean", "access_mean"]);
    data.fragility.x.forEach((x, i) => put([x, fs.p[i], fs.ci_lo[i], fs.ci_hi[i], fs.mean?.loading_snow_cm?.[i] ?? "", fs.mean?.p90_effective_min?.[i] ?? "", fs.mean?.n_losing_access?.[i] ?? ""]));
  }
  put([]);
  put(["section", "scenario_matrix", data.matrix.x_lever, data.matrix.y_lever, "nx", data.matrix.nx, "ny", data.matrix.ny, "inner", data.matrix.inner]);
  const colKeys = ["loading", "p90", "access", ...data.states.map((s) => `p_${s.id}`)];
  put(["ix", "iy", "x", "y", ...colKeys]);
  for (const c of data.matrix.cells) put([c.ix, c.iy, c.x, c.y, ...colKeys.map((k) => c[k] ?? "")]);
  return rows.join("\n");
}

/* ------------------------------------------------------------------ main */

export default function StressBench({ lab, specs, features, active }) {
  const [n, setN] = useState(2000);
  const [method, setMethod] = useState("lhs");
  const [seed, setSeed] = useState(7);
  const [boxScale, setBoxScale] = useState(1);
  const [model, setModel] = useState("");
  const [fragLever, setFragLever] = useState("precip_multiplier");
  const [state, setState] = useState({ loading: false, error: null, data: null, clientMs: null, stale: false });
  const activeRef = useRef(active);
  activeRef.current = active;
  const seqRef = useRef(0);

  const leverKey = features.map((f) => active[f]).join("|");
  const band = useMemo(() => {
    const b = {};
    for (const f of features) b[f] = Math.round((LEVER_BANDS[f] ?? 0) * boxScale * 1000) / 1000;
    return b;
  }, [features, boxScale]);

  useEffect(() => {
    if (!lab) return undefined;
    const ctrl = new AbortController();
    const seq = ++seqRef.current;
    setState((s) => ({ ...s, loading: true, error: null, stale: Boolean(s.data) }));
    const timer = window.setTimeout(async () => {
      const t0 = performance.now();
      try {
        const body = {
          storm_params: { ...activeRef.current },
          band,
          n,
          method,
          seed,
          fragility_lever: fragLever,
          ...(model ? { model } : {}),
        };
        const data = await postJson("/v1/stress", body, ctrl.signal);
        if (!data || data.available === false) throw new Error(data?.reason || "Surrogate is not loaded");
        if (seq !== seqRef.current) return;
        setState({ loading: false, error: null, data, clientMs: Math.round(performance.now() - t0), stale: false });
      } catch (e) {
        if (e.name === "AbortError") return;
        if (seq !== seqRef.current) return;
        setState((s) => ({ ...s, loading: false, error: e.message || "Stress test failed", stale: false }));
      }
    }, 650);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab, leverKey, JSON.stringify(band), n, method, seed, model, fragLever]);

  const data = state.data;
  const [downloaded, setDownloaded] = useState(false);
  const downloadCsv = () => {
    if (!data) return;
    const csv = buildCsv(data, specs);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `kangrilab-stress-n${data.n}-seed${data.seed}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    setDownloaded(true);
    window.setTimeout(() => setDownloaded(false), 1800);
  };

  return (
    <>
      <section className="sheet relative overflow-hidden px-5 pb-5 pt-5 sm:px-6" data-stress-controls>
        <span className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-violet via-glacier to-transparent" aria-hidden="true" />
        <FormHead
          kicker="Research stress-test bench · for NCM-style what-if studies"
          title="Stress the system in bulk"
          sub={
            <>
              One request sends a whole design of experiments to the fitted surrogate and brings back the
              statistics a research or forecasting desk needs: an ensemble of hundreds to thousands of storms,
              exceedance probabilities with Wilson intervals, variance-based sensitivity (Sobol), rank
              correlations, GEV return levels, a reliability index with the most probable failure scenario,
              fragility curves and a two-dimensional critical-scenario matrix. Use it like a stress test: a
              storm is a range, not one number — what if the forecast is off by this much, or the storm is
              built like this, or this lever moves furthest? Everything is simulation over the fitted
              surrogate&apos;s design box — and the box is your assumption, shown in full below.
            </>
          }
        />

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <p className="font-mono text-[8px] font-medium uppercase tracking-[0.14em] text-ink-mute">Ensemble size</p>
            <div className="mt-1.5">
              <Chips label="Ensemble size" value={n} onChange={setN} options={[{ id: 800, label: "800" }, { id: 2000, label: "2,000" }, { id: 5000, label: "5,000" }]} />
            </div>
          </div>
          <div>
            <p className="font-mono text-[8px] font-medium uppercase tracking-[0.14em] text-ink-mute">Sampler</p>
            <div className="mt-1.5">
              <Chips label="Sampler" value={method} onChange={setMethod} options={[{ id: "lhs", label: "LHS" }, { id: "mc", label: "Monte Carlo" }, { id: "halton", label: "Halton" }]} />
            </div>
          </div>
          <div>
            <p className="font-mono text-[8px] font-medium uppercase tracking-[0.14em] text-ink-mute">Design box width</p>
            <div className="mt-1.5">
              <Chips label="Design box width" value={boxScale} onChange={setBoxScale} options={[{ id: 0.5, label: "Tight" }, { id: 1, label: "Default" }, { id: 1.75, label: "Wide" }]} />
            </div>
          </div>
          <div>
            <p className="font-mono text-[8px] font-medium uppercase tracking-[0.14em] text-ink-mute">Candidate stressed</p>
            <div className="mt-1.5">
              <Chips label="Candidate stressed" value={model} onChange={setModel} options={[{ id: "", label: "Outlook model" }, { id: "neural (MLP)", label: "Neural net" }]} />
            </div>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3">
          <div className="flex flex-wrap items-center gap-2 font-mono text-[9px] text-ink-mute">
            <span className="rounded-full border border-white/12 px-2.5 py-1 uppercase tracking-[0.1em]">seed {seed}</span>
            <button type="button" className={chipCls(false)} onClick={() => setSeed(Math.floor(Math.random() * 90000) + 100)}>
              Re-sample seed
            </button>
            <button
              type="button"
              className={chipCls(false)}
              onClick={() => setSeed((s) => s + 1)}
              title="Re-run the same design with the next seed"
            >
              Refresh
            </button>
            {state.loading && <Loading label={data ? "Re-running stress test…" : "Running stress test…"} />}
            {!state.loading && data && (
              <span className="uppercase tracking-[0.1em] text-moss">Done · {data.n.toLocaleString()} runs scored</span>
            )}
          </div>
          <button
            type="button"
            onClick={downloadCsv}
            disabled={!data}
            className="btn border-violet/60 text-[#d9ccff] hover:border-violet hover:bg-violet hover:text-[#12061f] disabled:cursor-not-allowed disabled:opacity-40"
          >
            {downloaded ? "CSV downloaded" : "Download statistics (CSV)"}
          </button>
        </div>
        <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
          The CSV contains the derived statistical tables on this page (ensemble, exceedance, Sobol / PRCC, GEV,
          reliability, fragility, matrix). The browser holds no raw sample rows.
        </p>
        {state.error && (
          <p className="mt-3 rounded-[8px] border border-signal/40 bg-signal/10 px-3 py-2 text-[11.5px] text-[#ffb3a3]" role="alert">
            {state.error}
          </p>
        )}
      </section>

      {data && (
        <>
          <EnsembleSection data={data} elapsedClient={state.clientMs} />
          <SensitivitySection data={data} specs={specs} />
          <GevSection data={data} />
          <ReliabilitySection data={data} specs={specs} features={features} />
          <FragilitySection data={data} specs={specs} features={features} fragLever={fragLever} onFragLever={setFragLever} />
          <MatrixSection data={data} specs={specs} features={features} />
        </>
      )}
      {!data && !state.error && (
        <section className="sheet px-5 py-8 sm:px-6">
          <div className="h-[2px] w-full overflow-hidden bg-white/10" aria-hidden="true">
            <div className="load-bar" />
          </div>
          <p className="mt-3 font-mono text-[9.5px] uppercase tracking-[0.14em] text-ink-mute">
            Sampling the design box and fitting the ensemble statistics…
          </p>
        </section>
      )}
    </>
  );
}