import { useEffect, useMemo, useRef, useState } from "react";
import { getJson, postJson } from "./api.js";

/**
 * Kangri Core panels for KangriLAB.
 *
 * Everything here reads the shared engine through its versioned contracts:
 *   POST /v1/impact/places     what the designed storm does to each reference place
 *   GET  /v1/model             held-out scores, candidate race, artifact facts
 *   GET  /v1/validation        cross-validation vs baselines, error distribution, taxonomy
 *   POST /v1/scenarios         record the designed storm (canonical spec -> same id)
 *   GET  /v1/scenarios         list records held by this instance / the durable store
 *   POST /v1/scenarios/compare side-by-side deltas between two storms
 *
 * No model runs in this file: it only sends levers and displays what Core
 * returns, including the provenance + execution block that comes with every
 * result.
 */

const SETTLEMENTS = 52;

const COMPARE_META = {
  loading_snow_cm: { label: "Fresh snow — heaviest 24 h", unit: "cm", dec: 1 },
  valley_snow_cm: { label: "Snow at the valley floor", unit: "cm", dec: 1 },
  valley_rain_mm: { label: "Rain at the valley floor", unit: "mm", dec: 1 },
  median_effective_min: { label: "Median journey to care", unit: "min", dec: 1 },
  p90_effective_min: { label: "Slowest tenth, journey to care", unit: "min", dec: 1 },
  n_over_2h: { label: "Settlements over 2 h from care", unit: `of ${SETTLEMENTS}`, dec: 0 },
  n_losing_access: { label: "Settlements losing vehicle access", unit: `of ${SETTLEMENTS}`, dec: 0 },
};

const HEAD_LABELS = {
  loading_snow_cm: "Fresh snow (cm)",
  valley_snow_cm: "Valley snow (cm)",
  valley_rain_mm: "Valley rain (mm)",
  median_effective_min: "Median journey (min)",
  p90_effective_min: "Slowest tenth (min)",
  n_over_2h: "Over 2 h from care",
  n_losing_access: "Losing vehicle access",
};

const INTERVAL_META = {
  loading_snow_cm: { label: "Fresh snow", unit: "cm", dec: 1 },
  valley_snow_cm: { label: "Valley snow", unit: "cm", dec: 1 },
  valley_rain_mm: { label: "Valley rain", unit: "mm", dec: 1 },
  median_effective_min: { label: "Median journey", unit: "min", dec: 1 },
  p90_effective_min: { label: "Slowest tenth", unit: "min", dec: 1 },
  n_over_2h: { label: "Over 2 h from care", unit: "settlements", dec: 1 },
  n_losing_access: { label: "Losing access", unit: "settlements", dec: 1 },
};

function contractLine(c) {
  if (!c) return null;
  const ex = c.execution || {};
  const parts = [
    c.source_label || c.source,
    `Kangri Core ${c.core_version || ""}`.trim(),
    c.model_version,
  ].filter(Boolean);
  const exParts = [
    ex.mode ? `mode ${ex.mode}` : null,
    ex.computed === true ? "computed for this request" : ex.cached === true ? "cache hit" : null,
    ex.status && ex.status !== "ok" ? `status ${ex.status}` : null,
    ex.elapsed_ms != null ? `${Number(ex.elapsed_ms).toFixed(0)} ms` : null,
  ].filter(Boolean);
  return (
    <p
      className="mt-3 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute"
      data-core-contract
      data-core-execution={ex.mode || ""}
      data-core-computed={ex.computed === true ? "true" : "false"}
    >
      {parts.join(" · ")}
      {c.cached ? " · cached" : ""}
      {exParts.length > 0 && <> · <span className="text-ink-soft">{exParts.join(" · ")}</span></>}
    </p>
  );
}

function persistenceLine(p) {
  if (!p) return null;
  if (p.retrieval === "recomputed_from_id") {
    return "Rebuilt from the id — deterministic recomputation, not persistent storage; custom name and original time are not recoverable.";
  }
  if (p.retrieval === "durable_store") return "Served from the durable key/value store (survives cold starts).";
  if (p.retrieval === "instance_memory") return "Served from this running instance's memory.";
  return p.durable
    ? "Stored in the configured durable key/value store (survives cold starts)."
    : "Held in this running instance's memory only — not durable across cold starts; the id can rebuild it.";
}

function fmt(v, dec = 1, signed = false) {
  const n = Number(v);
  if (v == null || !Number.isFinite(n)) return "—";
  const s = n.toFixed(dec);
  return signed && n > 0 ? `+${s}` : s;
}

/* ------------------------------------------------------------ impact on places */

function ImpactPlaces({ active, features }) {
  const [state, setState] = useState({ loading: false, error: null, data: null, stale: false });
  const activeRef = useRef(active);
  activeRef.current = active;
  const seqRef = useRef(0);
  const key = features.map((f) => active[f]).join("|");

  useEffect(() => {
    const ctrl = new AbortController();
    const seq = ++seqRef.current;
    setState((s) => ({ ...s, loading: true, error: null, stale: Boolean(s.data) }));
    const timer = window.setTimeout(async () => {
      try {
        const data = await postJson("/v1/impact/places", { storm_params: { ...activeRef.current } }, ctrl.signal);
        if (!data || data.available === false) throw new Error(data?.reason || "Core did not return an impact result");
        if (seq !== seqRef.current) return;
        setState({ loading: false, error: null, data, stale: false });
      } catch (e) {
        if (e.name === "AbortError") return;
        if (seq !== seqRef.current) return;
        setState((s) => ({ ...s, loading: false, error: e.message || "Impact request failed", stale: false }));
      }
    }, 400);
    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const data = state.data;
  const places = data?.places || [];
  const fallback = data?.fallback || {};

  return (
    <section className="sheet relative overflow-hidden px-5 pb-5 pt-5 sm:px-6" data-core-impact>
      <span className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-signal via-violet to-transparent" aria-hidden="true" />
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="max-w-[62ch]">
          <p className="kicker text-signal">Geographical outcomes · Kangri Core</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            What this storm does, place by place
          </h2>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            Core takes this storm&apos;s fresh snow from the full road-network valley outlook and runs the road graph at each
            reference place, chains off. It is a point simulation on the same network the citizen app uses, not a per-place
            forecast.
          </p>
        </div>
        <div className="text-right font-mono text-[9px] uppercase tracking-[0.1em] text-ink-mute">
          {state.loading && <span className="text-glacier">Running places…</span>}
          {!state.loading && data && (
            <span>
              lying snow <span className="text-white">{fmt(data.depth_cm, 1)} cm</span>
              <br />
              {data.is_snowing ? "snowing" : "not snowing"} · chains off
              <br />
              <span className="text-ink-soft">{data.method === "road_network" ? "depth: full road-network outlook" : "depth: surrogate fallback"}</span>
            </span>
          )}
        </div>
      </div>

      {fallback.used && (
        <p className="mt-3 rounded-[8px] border border-[#fbbf24]/45 bg-[#fbbf24]/[0.07] px-3 py-2 text-[11px] leading-relaxed text-[#fde9b8]" data-core-impact-fallback>
          {fallback.label || "Full road-network run unavailable: fresh snow is the surrogate's estimate."}
        </p>
      )}

      {state.error && !data && (
        <p className="mt-3 rounded-[8px] border border-signal/40 bg-signal/[0.06] px-3 py-2 text-[11px] leading-relaxed text-ink-soft">
          Kangri Core did not answer: {state.error}. No impact numbers are shown rather than guesses.
        </p>
      )}

      {data && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left" data-core-impact-table>
            <thead>
              <tr className="border-b border-white/10 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
                <th className="py-1.5 pr-3 font-medium">Place</th>
                <th className="py-1.5 pr-3 font-medium">Elev.</th>
                <th className="py-1.5 pr-3 font-medium">Journey to care</th>
                <th className="py-1.5 pr-3 font-medium">How</th>
                <th className="py-1.5 pr-3 font-medium">Road</th>
                <th className="py-1.5 font-medium">Recommended place</th>
              </tr>
            </thead>
            <tbody>
              {places.map((p) => (
                <tr key={p.id} className="border-b border-white/[0.06] text-[11px] text-ink-soft" data-place={p.id}>
                  <td className="py-2 pr-3">
                    <span className="font-medium text-white">{p.name}</span>
                    <span className="block font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">{p.note}</span>
                  </td>
                  <td className="py-2 pr-3 font-mono text-[10px] tabular-nums">{p.elevation_m != null ? `${Math.round(p.elevation_m)} m` : "—"}</td>
                  <td className="py-2 pr-3 font-mono text-[10px] tabular-nums text-white">
                    {p.snow_eta_min != null ? `${fmt(p.snow_eta_min, 1)} min` : "—"}
                    {p.delay_min != null && <span className="ml-1 text-ink-mute">(+{fmt(p.delay_min, 1)})</span>}
                  </td>
                  <td className="py-2 pr-3 font-mono text-[9px] uppercase tracking-[0.08em]">{p.eta_mode || "—"}</td>
                  <td className="py-2 pr-3 font-mono text-[9px] uppercase tracking-[0.08em]">
                    <span className={p.risk_level === "high" || p.risk_level === "severe" ? "text-signal" : p.risk_level === "moderate" ? "text-[#fbbf24]" : "text-[#34d399]"}>
                      {p.risk_level || "—"}
                    </span>
                    {p.vehicle_accessible === false && <span className="ml-1 text-signal">· no vehicle</span>}
                  </td>
                  <td className="py-2 font-mono text-[9px] uppercase tracking-[0.08em]">
                    {p.recommended_care || "—"}
                    {p.off_road_rescue && <span className="ml-1 text-[#fbbf24]">· off-road</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            {data.note}
          </p>
          {contractLine(data.contract)}
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------ scenarios + compare */

function Scenarios({ active, features, defaults, presetName }) {
  const [name, setName] = useState("");
  const [list, setList] = useState({ loading: false, error: null, rows: [], persistence: null, note: null });
  const [saved, setSaved] = useState(null);
  const [saveErr, setSaveErr] = useState(null);
  const [saving, setSaving] = useState(false);
  const [a, setA] = useState("issued");
  const [b, setB] = useState("current");
  const [cmp, setCmp] = useState({ loading: false, error: null, data: null });
  const activeRef = useRef(active);
  activeRef.current = active;

  const refreshList = async () => {
    setList((s) => ({ ...s, loading: true, error: null }));
    try {
      const data = await getJson("/v1/scenarios");
      setList({
        loading: false,
        error: null,
        rows: data.scenarios || [],
        persistence: data.persistence || null,
        note: data.note || null,
      });
      return data.scenarios || [];
    } catch (e) {
      setList({ loading: false, error: e.message || "Could not list scenarios", rows: [], persistence: null, note: null });
      return [];
    }
  };

  useEffect(() => {
    refreshList();
  }, []);

  const save = async () => {
    setSaving(true);
    setSaveErr(null);
    try {
      const body = {
        name: name.trim() || `${presetName || "Custom storm"} (${new Date().toISOString().slice(11, 16)} UTC)`,
        storm_params: { ...activeRef.current },
        n: 800,
        seed: 7,
      };
      const rec = await postJson("/v1/scenarios", body);
      if (!rec || rec.available === false) throw new Error(rec?.reason || "Core could not record the scenario");
      setSaved(rec);
      setName("");
      await refreshList();
      setA(rec.id);
      setB("issued");
    } catch (e) {
      setSaveErr(e.message || "Could not record the scenario");
    } finally {
      setSaving(false);
    }
  };

  const specFor = (which) => {
    if (which === "issued") return { storm_params: { ...defaults } };
    if (which === "current") return { storm_params: { ...activeRef.current } };
    return { scenario_id: which };
  };

  const compare = async () => {
    setCmp({ loading: true, error: null, data: null });
    try {
      const data = await postJson("/v1/scenarios/compare", { a: specFor(a), b: specFor(b) });
      if (!data || data.available === false) throw new Error(data?.reason || "Core could not compare these storms");
      setCmp({ loading: false, error: null, data });
    } catch (e) {
      setCmp({ loading: false, error: e.message || "Comparison failed", data: null });
    }
  };

  const options = useMemo(
    () => [
      { value: "issued", label: "Forecast as issued (every lever at zero)" },
      { value: "current", label: "Current storm on the bench (unsaved)" },
      ...list.rows.map((r) => ({ value: r.id, label: `${r.name} · ${r.id}` })),
    ],
    [list.rows]
  );
  if (saved && !options.some((o) => o.value === saved.id)) {
    options.push({ value: saved.id, label: `${saved.name} · ${saved.id}` });
  }
  const labelOf = (v) => options.find((o) => o.value === v)?.label || v;
  const durable = list.persistence?.durable === true;

  return (
    <section className="sheet relative overflow-hidden px-5 pb-5 pt-5 sm:px-6" data-core-scenarios>
      <span className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-violet via-glacier to-transparent" aria-hidden="true" />
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="max-w-[62ch]">
          <p className="kicker text-[#c4b3fd]">Scenario records · Kangri Core</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            Save a storm, reproduce it, compare two
          </h2>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            A record stores the exact levers, design box, sample size and seed. Re-saving the same storm returns the same
            id and the same numbers, so anyone can reproduce a result from its id. The id itself encodes the canonical spec:
            a cold instance that never saw the record can rebuild it from the id alone (labelled{" "}
            <span className="font-mono text-[10px] text-ink">recomputed_from_id</span> — recomputation, not storage).
          </p>
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Scenario name (optional)"
            aria-label="Scenario name"
            maxLength={80}
            className="min-w-[180px] flex-1 rounded-[8px] border border-white/15 bg-[#0a1220]/80 px-3 py-2 text-[12px] text-white placeholder:text-ink-mute focus:border-glacier focus:outline-none"
          />
          <button
            type="button"
            onClick={save}
            disabled={saving}
            data-core-save
            className="btn border-glacier bg-glacier text-[#04121e] hover:border-white hover:bg-white disabled:opacity-60"
          >
            {saving ? "Recording…" : "Record this storm"}
          </button>
        </div>
      </div>

      {list.persistence && (
        <p
          className="mt-3 font-mono text-[8.5px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute"
          data-core-persistence={list.persistence.backend}
        >
          <span className={durable ? "text-moss" : "text-[#fbbf24]"}>
            persistence: {durable ? "durable key/value store" : "this instance only"}
          </span>{" "}
          · {list.persistence.note}
        </p>
      )}

      {saveErr && (
        <p className="mt-3 rounded-[8px] border border-signal/40 bg-signal/[0.06] px-3 py-2 text-[11px] text-ink-soft">
          Kangri Core did not record the scenario: {saveErr}
        </p>
      )}

      {saved && (
        <div className="mt-3 rounded-[10px] border border-glacier/40 bg-glacier/[0.06] px-3.5 py-3" data-core-saved={saved.id}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-mono text-[9px] uppercase tracking-[0.1em] text-[#9ed9ff]">
              Recorded · <span className="text-white">{saved.name}</span>
            </p>
            <span className="rounded-full border border-glacier/50 px-2 py-0.5 font-mono text-[8.5px] uppercase tracking-[0.1em] text-white" data-core-saved-id>
              {saved.id}
            </span>
          </div>
          <div className="mt-2 grid gap-x-6 gap-y-1 font-mono text-[9px] text-ink-soft sm:grid-cols-2">
            <span>
              fresh snow <span className="text-white">{fmt(saved.outlook?.prediction?.loading_snow_cm, 1)} cm</span>{" "}
              <span className="text-ink-mute">({saved.outlook?.method === "road_network" ? "full road network" : "surrogate fallback"})</span>
            </span>
            <span>
              losing access <span className="text-white">{fmt(saved.outlook?.prediction?.n_losing_access, 0)} of {saved.outlook?.prediction?.n_settlements ?? SETTLEMENTS}</span>
            </span>
            <span>ensemble n={saved.spec?.n} · seed={saved.spec?.seed} · {saved.spec?.model}</span>
            <span>stress (first limit state) p_fail {fmt((saved.stress?.reliability?.states?.[0]?.p_fail ?? 1) * 100, 1)}%</span>
          </div>
          {saved.outlook?.fallback?.used && (
            <p className="mt-2 rounded-[8px] border border-[#fbbf24]/45 bg-[#fbbf24]/[0.07] px-3 py-2 text-[10.5px] leading-relaxed text-[#fde9b8]">
              {saved.outlook?.fallback?.label}
            </p>
          )}
          <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute" data-core-saved-persistence={saved.persistence?.retrieval || ""}>
            {persistenceLine(saved.persistence)}
          </p>
          <p className="mt-1 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            Reproduce: POST /v1/scenarios with the same storm_params, band, n, seed and model returns this id and identical outputs.
          </p>
          {contractLine(saved.contract)}
        </div>
      )}

      <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:items-end">
        <label className="block">
          <span className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">Scenario A (baseline)</span>
          <select
            value={a}
            onChange={(e) => setA(e.target.value)}
            aria-label="Scenario A"
            className="mt-1 w-full rounded-[8px] border border-white/15 bg-[#0a1220] px-3 py-2 text-[11.5px] text-white focus:border-glacier focus:outline-none"
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">Scenario B (compared against A)</span>
          <select
            value={b}
            onChange={(e) => setB(e.target.value)}
            aria-label="Scenario B"
            className="mt-1 w-full rounded-[8px] border border-white/15 bg-[#0a1220] px-3 py-2 text-[11.5px] text-white focus:border-glacier focus:outline-none"
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={compare}
          disabled={cmp.loading}
          data-core-compare
          className="btn border-white/25 text-ink-soft hover:border-glacier hover:text-white disabled:opacity-60"
        >
          {cmp.loading ? "Comparing…" : "Compare A → B"}
        </button>
        <span className="font-mono text-[8.5px] uppercase tracking-[0.08em] text-ink-mute">
          {labelOf(a)} → {labelOf(b)}
        </span>
      </div>

      {cmp.error && (
        <p className="mt-3 rounded-[8px] border border-signal/40 bg-signal/[0.06] px-3 py-2 text-[11px] text-ink-soft">
          Kangri Core did not compare these storms: {cmp.error}
        </p>
      )}

      {cmp.data && (
        <div className="mt-3 overflow-x-auto" data-core-compare-table>
          <table className="w-full text-left">
            <thead>
              <tr className="border-b border-white/10 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
                <th className="py-1.5 pr-3 font-medium">Outcome</th>
                <th className="py-1.5 pr-3 text-right font-medium">A</th>
                <th className="py-1.5 pr-3 text-right font-medium">B</th>
                <th className="py-1.5 pr-3 text-right font-medium">B − A</th>
                <th className="py-1.5 text-right font-medium">Change</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(cmp.data.targets || {}).map(([k, t]) => {
                const meta = COMPARE_META[k] || { label: k, unit: "", dec: 1 };
                return (
                  <tr key={k} className="border-b border-white/[0.06] text-[11px] text-ink-soft" data-compare-target={k}>
                    <td className="py-2 pr-3">
                      {meta.label} <span className="font-mono text-[8px] uppercase text-ink-mute">{meta.unit}</span>
                    </td>
                    <td className="py-2 pr-3 text-right font-mono text-[10px] tabular-nums">{fmt(t.a, meta.dec)}</td>
                    <td className="py-2 pr-3 text-right font-mono text-[10px] tabular-nums text-white">{fmt(t.b, meta.dec)}</td>
                    <td className={`py-2 pr-3 text-right font-mono text-[10px] tabular-nums ${Number(t.delta) > 0 ? "text-[#fbbf24]" : Number(t.delta) < 0 ? "text-[#34d399]" : "text-ink-mute"}`}>
                      {fmt(t.delta, meta.dec, true)}
                    </td>
                    <td className="py-2 text-right font-mono text-[10px] tabular-nums text-ink-mute">{t.pct == null ? "—" : `${fmt(t.pct, 1, true)}%`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            {cmp.data.note}
          </p>
          {contractLine(cmp.data.contract)}
        </div>
      )}

      {list.rows.length > 0 && (
        <div className="mt-4" data-core-scenarios-list>
          <p className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">
            {durable ? "Recorded in the durable store" : "Recorded in this Core instance"} ({list.rows.length})
          </p>
          <ul className="mt-1.5 flex flex-wrap gap-1.5">
            {list.rows.map((r) => (
              <li
                key={r.id}
                className="rounded-full border border-white/12 bg-white/[0.03] px-2.5 py-1 font-mono text-[8.5px] uppercase tracking-[0.06em] text-ink-soft"
                title={`fresh snow ${fmt(r.prediction?.loading_snow_cm, 1)} cm · losing access ${fmt(r.prediction?.n_losing_access, 0)} of ${SETTLEMENTS}`}
              >
                {r.name} · <span className="text-white">{r.id}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- model card */

function ModelCard() {
  const [state, setState] = useState({ loading: true, error: null, data: null });
  useEffect(() => {
    let cancelled = false;
    getJson("/v1/model")
      .then((data) => {
        if (cancelled) return;
        if (!data || data.available === false) throw new Error(data?.reason || "Model card is not available");
        setState({ loading: false, error: null, data });
      })
      .catch((e) => {
        if (!cancelled) setState({ loading: false, error: e.message || "Could not load the model card", data: null });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const d = state.data;
  const cands = d?.candidates || [];
  const winner = cands.find((c) => c.selected) || null;
  const other = cands.find((c) => !c.selected) || null;
  const heads = d?.targets_reported || [];
  const nRuns = d?.n_training_runs;

  return (
    <section className="sheet px-5 pb-5 pt-5 sm:px-6" data-core-model>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="max-w-[62ch]">
          <p className="kicker text-glacier">Model evaluation · Kangri Core</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            The race, target by target
          </h2>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            Held-out scores for every reported head, read from the loaded artifact. The boosted trees win the mean and
            remain the selected surrogate; the neural network is a live comparison. The valley outlook itself is the full
            road-network run, with the surrogate shown beside it as a comparison.
          </p>
        </div>
        {d?.race && (
          <p className="rounded-[8px] border border-white/10 bg-white/[0.03] px-3 py-2 font-mono text-[9px] leading-relaxed text-ink-soft">
            mean held-out R² · <span className="text-white">{d.race.winner}</span> {fmt(d.race.winner_mean_heldout_r2, 3)} vs{" "}
            <span className="text-white">{d.race.runner_up}</span> {fmt(d.race.runner_up_mean_heldout_r2, 3)}
            <br />
            margin <span className="text-white">+{fmt(d.race.margin, 3)}</span> · {nRuns} training runs · {d.features?.length} levers
          </p>
        )}
      </div>

      {state.error && (
        <p className="mt-3 rounded-[8px] border border-signal/40 bg-signal/[0.06] px-3 py-2 text-[11px] text-ink-soft">
          Kangri Core did not answer: {state.error}. No scores are shown rather than cached guesses.
        </p>
      )}
      {state.loading && !d && <div className="mt-3 h-[120px] animate-pulse rounded-md bg-white/[0.03]" aria-hidden="true" />}

      {d && (
        <>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left" data-core-model-table>
              <thead>
                <tr className="border-b border-white/10 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
                  <th className="py-1.5 pr-3 font-medium">Output head</th>
                  <th className="py-1.5 pr-3 text-right font-medium">{winner?.name || "Selected"} R²</th>
                  <th className="py-1.5 pr-3 text-right font-medium">{winner?.name || "Selected"} MAE</th>
                  <th className="py-1.5 pr-3 text-right font-medium">{other?.name || "Second"} R²</th>
                  <th className="py-1.5 text-right font-medium">{other?.name || "Second"} MAE</th>
                </tr>
              </thead>
              <tbody>
                {heads.map((k) => {
                  const w = winner?.heads?.[k] || {};
                  const o = other?.heads?.[k] || {};
                  return (
                    <tr key={k} className="border-b border-white/[0.06] text-[11px] text-ink-soft">
                      <td className="py-1.5 pr-3">{HEAD_LABELS[k] || k}</td>
                      <td className="py-1.5 pr-3 text-right font-mono text-[10px] tabular-nums text-white">{fmt(w.r2, 3)}</td>
                      <td className="py-1.5 pr-3 text-right font-mono text-[10px] tabular-nums">{fmt(w.mae, 2)}</td>
                      <td className="py-1.5 pr-3 text-right font-mono text-[10px] tabular-nums">{fmt(o.r2, 3)}</td>
                      <td className="py-1.5 text-right font-mono text-[10px] tabular-nums">{fmt(o.mae, 2)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
            {d.note} Artifact {d.artifact?.model_version}
            {d.artifact?.surrogate_sha256_12 ? ` · sha256 ${d.artifact.surrogate_sha256_12}` : ""}
            {d.artifact?.generated_at_utc ? ` · fitted ${d.artifact.generated_at_utc}` : ""}
            {` · ${d.excluded_targets?.length || 0} constant head excluded`}
          </p>
          {contractLine(d.contract)}
        </>
      )}
    </section>
  );
}

/* ------------------------------------------------- validation and uncertainty */

function ValidationReport() {
  const [state, setState] = useState({ loading: true, error: null, data: null });
  useEffect(() => {
    let cancelled = false;
    getJson("/v1/validation")
      .then((data) => {
        if (cancelled) return;
        if (!data || data.available === false) throw new Error(data?.reason || "Validation report is not available");
        setState({ loading: false, error: null, data });
      })
      .catch((e) => {
        if (!cancelled) setState({ loading: false, error: e.message || "Could not load the validation report", data: null });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const v = state.data;
  const models = v?.models || [];
  const intervals = v?.uncertainty?.intervals_80pct_selected || {};
  const taxonomy = v?.uncertainty?.taxonomy || [];
  const strata = v?.by_loading_stratum || [];
  const obs = v?.observational_validation || {};
  const ds = v?.dataset || {};
  const best = v?.headline?.best_model;

  return (
    <section className="sheet relative overflow-hidden px-5 pb-5 pt-5 sm:px-6" data-core-validation>
      <span className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-[#a78bfa] via-glacier to-transparent" aria-hidden="true" />
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="max-w-[64ch]">
          <p className="kicker text-[#c4b3fd]">Validation &amp; uncertainty · Kangri Core</p>
          <h2 className="mt-1 font-display text-[22px] font-semibold leading-tight tracking-[-0.01em] text-white">
            How far to trust the emulator
          </h2>
          <p className="mt-2 text-[11.5px] leading-relaxed text-ink-soft">
            {v?.method?.scheme || "Cross-validation over the design runs"}. Constant, ridge, a neural network and the boosted
            trees are all scored against the full road-network model on held-out runs. These numbers measure emulator
            fidelity inside the lever design box — not forecast skill and not validation against observations.
          </p>
        </div>
        {v && (
          <p className="rounded-[8px] border border-white/10 bg-white/[0.03] px-3 py-2 font-mono text-[9px] leading-relaxed text-ink-soft">
            {ds.n_rows} runs · {v.method?.n_folds}-fold CV · seed {ds.seed}
            <br />
            forecast fingerprint <span className="text-white">{ds.forecast_fingerprint}</span>
            <br />
            baked <span className="text-white">{String(v.baked_at_utc || "").replace("T", " ").replace("Z", " UTC")}</span>
          </p>
        )}
      </div>

      {state.error && (
        <p className="mt-3 rounded-[8px] border border-signal/40 bg-signal/[0.06] px-3 py-2 text-[11px] text-ink-soft">
          Kangri Core did not answer: {state.error}. No validation numbers are shown rather than guesses.
        </p>
      )}
      {state.loading && !v && <div className="mt-3 h-[160px] animate-pulse rounded-md bg-white/[0.03]" aria-hidden="true" />}

      {v && (
        <>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left" data-core-validation-table>
              <thead>
                <tr className="border-b border-white/10 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">
                  <th className="py-1.5 pr-3 font-medium">Model (out-of-fold)</th>
                  <th className="py-1.5 pr-3 font-medium">Role</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Mean R²</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Mean MAE</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Mean RMSE</th>
                  <th className="py-1.5 text-right font-medium">Abs. bias</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => {
                  const isBest = m.id === best;
                  return (
                    <tr
                      key={m.id}
                      className={`border-b border-white/[0.06] text-[11px] text-ink-soft ${isBest ? "bg-glacier/[0.06]" : ""}`}
                      data-validation-model={m.id}
                    >
                      <td className="py-2 pr-3">
                        <span className={isBest ? "font-medium text-white" : "text-white"}>{m.label || m.id}</span>
                        <span className="block font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">{m.id}</span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-[9px] uppercase tracking-[0.08em]">{m.role}</td>
                      <td className="py-2 pr-3 text-right font-mono text-[10px] tabular-nums text-white">{fmt(m.overall?.mean_r2, 3)}</td>
                      <td className="py-2 pr-3 text-right font-mono text-[10px] tabular-nums text-white">{fmt(m.overall?.mean_mae, 3)}</td>
                      <td className="py-2 pr-3 text-right font-mono text-[10px] tabular-nums">{fmt(m.overall?.mean_rmse, 3)}</td>
                      <td className="py-2 text-right font-mono text-[10px] tabular-nums">{fmt(m.overall?.mean_abs_bias, 3)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
            <div>
              <p className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">
                Empirical 80% residual intervals · selected surrogate
              </p>
              <div className="mt-1.5 grid gap-1.5 sm:grid-cols-2">
                {Object.entries(intervals).map(([k, iv]) => {
                  const meta = INTERVAL_META[k] || { label: k, unit: "", dec: 1 };
                  return (
                    <div key={k} className="rounded-[8px] border border-white/10 bg-[#0a1220]/70 px-2.5 py-1.5 font-mono text-[9px] text-ink-soft" data-validation-interval={k}>
                      <span className="block text-[8px] uppercase tracking-[0.08em] text-ink-mute">{meta.label}</span>
                      <span className="text-white">
                        {fmt(iv?.[0], meta.dec, true)} … {fmt(iv?.[1], meta.dec, true)}
                      </span>{" "}
                      {meta.unit}
                    </div>
                  );
                })}
              </div>
              <p className="mt-2 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">
                {v.uncertainty?.interval_note}
              </p>
            </div>

            <div>
              <p className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">
                Out-of-fold error by snow-load stratum · selected surrogate
              </p>
              <div className="mt-1.5 overflow-x-auto">
                <table className="w-full text-left" data-validation-strata>
                  <thead>
                    <tr className="border-b border-white/10 font-mono text-[8px] uppercase tracking-[0.08em] text-ink-mute">
                      <th className="py-1.5 pr-2 font-medium">Stratum</th>
                      <th className="py-1.5 pr-2 text-right font-medium">n</th>
                      <th className="py-1.5 pr-2 text-right font-medium">MAE snow</th>
                      <th className="py-1.5 pr-2 text-right font-medium">MAE journey</th>
                      <th className="py-1.5 text-right font-medium">MAE access</th>
                    </tr>
                  </thead>
                  <tbody>
                    {strata.map((s) => (
                      <tr key={s.stratum} className="border-b border-white/[0.06] font-mono text-[9.5px] text-ink-soft">
                        <td className="py-1.5 pr-2">
                          <span className="text-white">{s.stratum}</span>
                          <span className="block text-[8px] text-ink-mute">
                            {s.loading_range_cm?.[0] == null ? "low" : `${fmt(s.loading_range_cm[0], 1)} cm`}
                            {" – "}
                            {s.loading_range_cm?.[1] == null ? "high" : `${fmt(s.loading_range_cm[1], 1)} cm`}
                          </span>
                        </td>
                        <td className="py-1.5 pr-2 text-right">{s.n}</td>
                        <td className="py-1.5 pr-2 text-right">{fmt(s.mae_loading_snow_cm, 1)} cm</td>
                        <td className="py-1.5 pr-2 text-right">{fmt(s.mae_median_effective_min, 1)} min</td>
                        <td className="py-1.5 text-right">{fmt(s.mae_n_losing_access, 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <div className="rounded-[10px] border border-[#fbbf24]/35 bg-[#fbbf24]/[0.05] px-3.5 py-3" data-validation-observational>
              <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-[#fde9b8]">
                Observational validation · {obs.status || "not claimed"}
              </p>
              <p className="mt-1.5 text-[11px] leading-relaxed text-ink-soft">{obs.reason}</p>
              {Array.isArray(obs.what_would_close_it) && obs.what_would_close_it.length > 0 && (
                <>
                  <p className="mt-2 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">What would close the gap</p>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-[10.5px] leading-relaxed text-ink-soft">
                    {obs.what_would_close_it.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                </>
              )}
              {Array.isArray(obs.sources_considered) && obs.sources_considered.length > 0 && (
                <>
                  <p className="mt-2 font-mono text-[8px] uppercase tracking-[0.1em] text-ink-mute">Sources considered</p>
                  <ul className="mt-1 space-y-1 text-[10px] leading-relaxed text-ink-mute">
                    {obs.sources_considered.map((s, i) => (
                      <li key={i}>
                        <span className="text-ink-soft">{s.name}</span> — {s.note}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>

            <div>
              <p className="font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">Uncertainty taxonomy</p>
              <ul className="mt-1.5 grid gap-1.5 sm:grid-cols-2" data-validation-taxonomy>
                {taxonomy.map((t) => (
                  <li
                    key={t.type}
                    className={`rounded-[8px] border px-2.5 py-2 text-[10px] leading-relaxed ${
                      t.available ? "border-white/12 bg-white/[0.03] text-ink-soft" : "border-white/10 bg-[#0a1220]/60 text-ink-mute"
                    }`}
                    data-taxonomy-type={t.type}
                    data-taxonomy-available={t.available ? "true" : "false"}
                  >
                    <span className="flex items-center justify-between gap-2 font-mono text-[8px] uppercase tracking-[0.08em]">
                      <span className={t.available ? "text-white" : "text-ink-mute"}>{t.label || t.type}</span>
                      <span className={t.available ? "text-moss" : "text-[#fbbf24]"}>{t.available ? "quantified" : "not available"}</span>
                    </span>
                    <span className="mt-1 block">{t.available ? t.evidence : t.reason}</span>
                  </li>
                ))}
              </ul>
              {Array.isArray(v.limitations) && v.limitations.length > 0 && (
                <>
                  <p className="mt-3 font-mono text-[8.5px] uppercase tracking-[0.1em] text-ink-mute">Limitations</p>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-[10.5px] leading-relaxed text-ink-soft">
                    {v.limitations.map((l, i) => (
                      <li key={i}>{l}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </div>

          {v.method?.note && (
            <p className="mt-3 font-mono text-[8px] uppercase leading-relaxed tracking-[0.08em] text-ink-mute">{v.method.note}</p>
          )}
          {contractLine(v.contract)}
        </>
      )}
    </section>
  );
}

/* -------------------------------------------------------------------- export */

export default function CoreBench({ active, features, defaults }) {
  return (
    <div className="grid gap-4" data-core-bench>
      <ImpactPlaces active={active} features={features} />
      <Scenarios active={active} features={features} defaults={defaults} />
      <ModelCard />
      <ValidationReport />
    </div>
  );
}
