# KangriNAV / KangriLAB — the winning demo, step by step

**One engine, three front doors, two audiences.** KangriLAB and KangriNAV share
the same Kangri Core API (`https://kangrinav-api.vercel.app`); they share the
intelligence, not the interface. Everything below runs against the live
deployment, with no local setup.

| Door | URL | Audience | For |
|------|-----|----------|-----|
| KangriLAB | https://kangrilab.vercel.app | research | Storm design, full road-network outlook, four valley maps, surrogate comparison, stress bench, validation, scenarios |
| KangriNAV phone app | https://kangrinav.vercel.app | citizen | "Where you are" map (tap or GPS), SOS route to the nearest hospital, plain-words nav bar, forecast, places, route + care, valley outlook, Snow Lab hand-off |
| KangriNAV digital twin | https://kangrinav-twin.vercel.app | citizen (+ research Snow Lab) | Map-first dashboard, data tables, model internals |

What is real, what is modelled, what the AI is and is not: every screen carries
the same labels — live Open-Meteo forecast when reachable (labelled cached snapshot
fallback; a forecast, not an observation), modelled snow (not a measurement), a real
METAR cross-check from Srinagar airport (regional, not Gulmarg), no live road
closures or traffic, OSM community hubs checked against OSM (presence does not
confirm open/staffed) with Ski Patrol and fire-station records listed as
informational only, free-flow simulated ETAs, modelled delay, hypothetical chains,
surrogate never routes you, SOS routes only (Call 112 opens the dialler).

---

## The demo video

[`kangrinav-60-second-run.mp4`](kangrinav-60-second-run.mp4): 61.5 seconds, 1600 x 900, 30 fps, captions, no audio.
Recorded on 19 December 2026. Waiting time is cut, the pointer is drawn in afterwards, and the phone uses a test
GPS position.

| Shot | What it shows |
|------|---------------|
| Operations | Live forecast snow of 31 cm, with live, modelled and unverified data labelled |
| Operations, Tangmarg hairpins | 6.5 min on clear roads, 21.6 min under the forecast snow |
| KangriLAB, Storm and twin | The twin beside the storm levers. Forecast as issued: 24 of 52 settlements have no vehicle route |
| KangriLAB, Blizzard | 65.0 cm, 52 of 52 without a vehicle route, slowest tenth 54.5 to 168.1 min |
| KangriLAB, same hairpins | 78.1 min against 6.3 min on clear roads, with 3.9 km walked |
| KangriLAB, breaking point | Half the settlements lose access at 0.56 times the forecast precipitation, from 13 road-network runs |
| KangriLAB, Stress tests | 2,000 runs of the fitted model, and which lever drives fresh snow |
| KangriLAB, Models | 64.7 cm against 51.6 cm: the two fitted models disagree |
| KangriNAV phone | SOS route to the nearest mapped hospital, 97.1 min. SOS alerts no one |
| KangriNAV phone | The 65 cm storm opened from a link |

To repeat it live, open https://kangrilab.vercel.app, choose **Blizzard**, then **Tangmarg Road Hairpins** on the
map. Operations and SOS times follow the current forecast, so they differ on other days. The KangriLAB figures use a
fixed forecast snapshot.

Stills of the same screens are in [`gallery/`](../gallery).

---

## The 6-minute run

### 1. Open on the forecast as issued (30 s)

Open **KangriLAB**. The hero is the **full road-network run** at the forecast as
issued:

* fresh snow, heaviest 24 h: **18.51 cm** (52 mapped settlements, 42 facility
  nodes);
* the line under it is the **surrogate emulator beside it, comparison only**
  (18.53 cm; `n_losing_access` 25.1 vs the road-network run's 24). Say the
  sentence out loud: *"the outlook is a graph calculation, not the AI; the fitted
  emulator sits next to it and we report where it disagrees."*

Scroll to **Valley maps** in KangriLAB: four views of the same full road-network
run, drawn settlement by settlement — journey to care, vehicle access, snow gate
(terrain at or above the forecast snowline only), and change vs the forecast as
issued. Tap **Blizzard** and they all redraw; the header links to the digital
twin.

In **KangriNAV phone app**, the same fresh-snow figure (18.5 cm) is in the valley
outlook card. The map's **31 cm** default is the current forecast's lying snow at
Gulmarg town — a different quantity, preserved deliberately. Show both; explain
*lying snow now* vs *fresh snow over the heaviest 24 h*. On the opening map, tap
where you are (or **Use my GPS**), then press **SOS**: it routes to the nearest
mapped Hospital and says plainly that it only routes — no call, no alert. SOS
routes from a point you tapped; with no tapped point it always reads the
device's real GPS, and if you are outside India / Jammu & Kashmir it warns and
leaves the route unchanged (never silently routes from a preset place). The
ask bar understands place and facility names plus a few commands ("nearest
hospital", "where am I", "reset"); it is a small on-device rule-based parser,
not a language model.

### 2. Design the storm and show it is computed, not replayed (60 s)

In KangriLAB tap the **Blizzard** preset. Watch:

* the hero numbers change and the pill reads **Storm modified**;
* the breaking-point sweep runs **13 live full road-network calls** along the
  precipitation lever (a few seconds) and marks where half the mapped valley
  (**26 of 52**) loses vehicle access;
* the model race shows boosted trees vs the neural network candidate with the
  model-form gap labelled *candidate disagreement, not a weather confidence
  interval*.

Scroll to **Scenario records** → name it, **Record this storm**. The card shows:

* a `scn-…` id (the id encodes the canonical spec — same storm, same id);
* run figures, ensemble size and seed;
* `execution`: mode `surrogate_stress_recomputed`, **computed for this request**,
  elapsed ms, execution id;
* `persistence`: *this instance only* unless a durable store is configured —
  the app never overclaims durability.

### 3. Same storm on the phone app (60 s)

From KangriLAB, tap the hand-off to **KangriNAV** (Gulmarg Market, the storm's
rounded fresh-snow depth). In the phone app:

* the depth pill shows the **LAB-provided depth** labelled as a shared-lab
  what-if depth, not the forecast;
* the `[data-basis]` line says *Hypothetical what-if: these conditions differ
  from the forecast as issued*;
* tap a place, the map, a facility dot, or press SOS: the route, closures, ETA
  and recommended care come from the **road graph at that depth**; the model
  provenance strip shows the
  model version and the audience boundary held (the phone never receives LAB's
  levers or diagnostics — a citizen call to `/v1/outlook` or `/v1/stress` is 403).

### 4. Prove the boundary and the pipeline from the terminal (45 s)

```bash
# research caller: full road-network outlook with surrogate comparison
curl -s -X POST https://kangrinav-api.vercel.app/v1/outlook \
  -H "Content-Type: application/json" -H "X-Kangri-Audience: research" \
  -d '{"storm_params":{"precip_multiplier":2.2,"temperature_offset_c":-3}}'

# citizen caller: same endpoint is refused
curl -s -o /dev/null -w "%{http_code}\n" -X POST https://kangrinav-api.vercel.app/v1/outlook \
  -H "Content-Type: application/json" -d '{}'        # -> 403

# the validation report behind the numbers
curl -s https://kangrinav-api.vercel.app/v1/validation -H "X-Kangri-Audience: research"
```

Point at `method: "road_network"`, `contract.execution.computed` /
`execution_id` / `elapsed_ms`, and `X-Kangri-Audience` on the response.

### 5. Where do we trust the emulator? (60 s)

In KangriLAB scroll to **Validation & uncertainty**:

* out-of-fold comparison against baselines: constant, ridge, MLP, boosted — the
  boosted trees beat the neural network, which beats ridge, which beats a
  constant. These score the **emulator against the road-network runs**, not the
  model against the weather;
* empirical 80% residual intervals and error by snow-load stratum (errors grow
  with load — say so);
* **Observational validation: not claimed.** No snow gauge, road sensor or
  satellite series is bundled; the panel lists what would close the gap and the
  sources considered. This is the honest answer to *"have you validated against
  the real world?"* — *"not yet; here is exactly what we would need."*
* uncertainty taxonomy: model form, emulator residual and scenario are
  quantified; input-data and measurement uncertainty are not.

### 6. Persistence and cold-start honesty (30 s)

Copy the scenario id, force a fresh request:

```bash
curl -s https://kangrinav-api.vercel.app/v1/scenarios/<scn-id> -H "X-Kangri-Audience: research"
```

If the record is still in instance memory it says `instance_memory`; from a
durable store `durable_store`; on a cold instance with no store it rebuilds the
identical deterministic result from the id alone and labels it
`recomputed_from_id` — *recomputation, not persistent storage* — with
`execution.computed: true` and the real elapsed time. Nothing pretends to be
durable when it is not; nothing pretends to be a cache hit when it recomputed.

---

## Judge questions, straight answers

| Question | Answer |
|----------|--------|
| Is the goal a real simulation or a surrogate? | Both, labelled. Routes, the valley outlook, the default point depth and impact depth come from the full road-network model (Dijkstra over the drivable OSM graph with snow-speed factors and closure thresholds). The boosted-tree emulator is a comparison and the stress-test engine; it is a labelled fallback only when the network run is unavailable. |
| Has any of this been validated against observations? | No. Validation is out-of-fold against the road-network runs plus baseline comparison and empirical error intervals. Observational validation is reported as `not claimed` with the gap spelled out. |
| How do you know the AI is accurate? | Held-out scores per head, 5-fold CV vs constant/ridge/neural-net baselines (e.g. boosted R² 0.904 / MAE 5.372), empirical 80% intervals, and error by snow-load stratum. The confidence statement is about emulator fidelity, not weather. |
| Can KangriNAV see the research controls? | No. Audience policy in Core returns 403 for research endpoints to citizen callers and strips research-only keys from shared payloads; the phone sends no research headers. |
| Does a scenario survive a cold start? | Yes — by deterministic rebuild from the self-describing id (labelled), or from the configured durable KV store. The app says which one happened. |
| Are the numbers the same in both apps? | Yes: at default levers the LAB outlook and the phone's valley context both report 18.51 cm fresh snow from the same road-network run; the phone's map default (31 cm lying snow) is a different, labelled quantity. |
| Why does the surrogate say 25.1 losing access when the network run says 24? | They are different estimators; the gap is reported beside the outlook and in the validation panel. It has not been root-caused yet and is not hidden. |
| Is any of this live? | Partly. The forecast is fetched live from Open-Meteo when reachable (the bundled snapshot is the labelled fallback), with a real METAR from Srinagar airport as a regional cross-check only, and OSM hubs were checked against live OSM (49/49 present; Ski Patrol and fire stations listed as informational records, not routed). Road closures are planning thresholds, not authority reports; no live traffic or closure feed is connected; ETAs are free-flow simulation, delay is modelled. In an emergency, tap Call 112 (opens the device dialler — KangriNAV makes no call). |

## Reproduce locally (optional)

```bash
cd backend
python -m unittest discover -s tests -p "test_core.py"   # 23 tests, ~57 s
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 7860
```

Front ends: `npm.cmd run build` inside `kangrilab/`, `kangrinav-app/` and
`frontend/` (or `npm.cmd run dev` with `VITE_API_URL=http://127.0.0.1:7860`,
which the audience policy accepts as a local research origin only when the
research header is sent).
