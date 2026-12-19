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

## The 60-second run

**Recorded video:** [`kangrinav-60-second-run.mp4`](kangrinav-60-second-run.mp4) —
the live production apps driven end to end for an ordinary person in Gulmarg
(phone GPS/SOS and the shared 65 cm link → Twin 19 cm to extreme → the KangriLAB
bench behind the storms), 1600 × 900, 30 fps, burned-in captions, no audio. The
script below is the researcher-first walkthrough of the same run.

**Before the clock — three tabs open, phone tab in device mode (390 × 844):**

| Tab | URL | Why |
|-----|-----|-----|
| 1 · KangriLAB | https://kangrilab.vercel.app | the stress-test bench |
| 2 · KangriNAV Twin | https://kangrinav-twin.vercel.app/?lat=34.04897&lng=74.39212&cm=19 | 19 cm what-if on the Overview |
| 3 · KangriNAV phone | https://kangrinav.vercel.app/ | GPS allowed, so SOS has a real position |

### 0:00 – 0:10 · KangriLAB: the bench reads the forecast as issued

On screen already: **Fresh snow, heaviest 24 h — 18.51 cm**, a **full road-network
run** over 52 settlements (42 facility nodes). Right beside it: the **surrogate
emulator 18.53 cm — comparison only** (its `n_losing_access` is 25.1 against the
road-network run's 24). The hand-off at the bottom already shows **19 cm** (18.51
rounded).

> Say: "This is the full graph calculation, not the AI. The fitted emulator sits
> beside it, and we report where it disagrees."

### 0:10 – 0:22 · Make the snow extreme

Tap the **Blizzard** preset (×2.2 precip · −3 °C · longer). Watch the hero:

* pill flips to **Storm modified**; fresh snow **65.0 cm**;
* median journey to care **25.1 → 58.6 min**, slowest tenth **54.5 → 168.1 min**;
* **52 of 52** settlements lose vehicle access (**27 newly**);
* the breaking-point sweep runs **13 live road-network calls** along the
  precipitation lever and marks where **26 of 52** (half the valley) lose vehicle
  access;
* scroll to **Valley maps**: all four redraw at 65 cm — journey to care, vehicle
  access, snow gate (only terrain at or above the cached forecast snowline),
  and change vs the forecast as issued;
* the hand-off now reads **65 cm**.

> Say: "Recomputed for this request — 13 live graph runs, not a replay."

### 0:22 – 0:36 · Twin: 19 cm → extreme, and what it does to the road

Switch to tab 2 (or KangriLAB's twin link). The map pill reads **19 cm** with
**"From a shared link · KangriLAB or Snow Lab"** — a what-if depth, not the
forecast. At **19 cm** (regime *heavy snow*), Gulmarg Market:

* closed road classes: residential, service, track, unclassified;
* **PHC GULMARG 3.4 min**, vehicle-accessible; delay **+1.5 min**; risk **low**.

Now sidebar **04 · Snow Lab** (`#lab`). Drag **Precipitation** to **×3.0**, the
**temperature shift** to **−8 °C** (the extreme corner of the design box):
**Fresh snow, heaviest 24 h ≈ 121 cm**. The button reads **"Show 100 cm on the
Overview map →"** (clamped at 100). Click it. Back on Overview, the pill now says
**100 cm · "Set in Snow Lab · storm depth"**:

* regime **extreme**; **every road class closed** (motorway → unclassified);
* **PHC GULMARG 7.3 min, walk-only** — no vehicle route;
* delay **+5.5 min**; risk **critical**; the road under the pin is drawn as
  walked (magenta dotted), and snow cover still appears only above the forecast
  snowline.

> Say: "Snow depth is read-only on the Overview. Only Snow Lab can change it —
> and the forecast button puts the real forecast snow back."

### 0:36 – 0:54 · KangriNAV phone: someone in Gulmarg gets routed to care

Switch to tab 3 (`https://kangrinav.vercel.app/`). On the opening
map card **"Tap the map where you are"**, press **Use my GPS** (or tap a spot).
Press **SOS**: the sticky bar reads **SOS ROUTE · NEAREST HOSPITAL · SIMULATION**
and the map draws the route — a route only, no call, no alert. From Gulmarg the
nearest mapped Hospital is **Sub District Hospital, ~66.6 min**; nearest care
place remains **PHC GULMARG**. (A nursing home is never the nearest Hospital: at
Baramulla SOS goes to **District Maternity and Children Hospital, 1.7 min**, not
the nursing home next door.) In the ask bar tap **Nearest hospital** — same SOS
route; the bar is a small on-device rule-based parser, not a language model.

Then take the storm to the phone: open
`https://kangrinav.vercel.app/?lat=34.04897&lng=74.39212&cm=65` (exactly what
KangriLAB's **Hand-off to KangriNAV** opens at Blizzard). The depth pill shows
the **LAB-provided depth** and the basis line reads *Hypothetical what-if: these
conditions differ from the forecast as issued*. Under **"Or pick a known place"**
choose **Gulmarg Market** → **Best mapped place for care** is **PHC GULMARG**,
and **The route** card shows the walked route and the modelled delay.

### 0:54 – 1:00 · Close

One engine (`kangrinav-api.vercel.app`), three doors, two audiences: **KangriLAB
designs and submits hypotheticals; KangriNAV receives approved forecast and impact
outputs only. They share the intelligence, not the interface.** Every screen says
what it is: simulation only · cached forecast, not observation or live · modelled
snow, not measured · no live road closures · ETAs are free-flow simulation ·
modelled delay, not live traffic · chains are hypothetical · the surrogate never
routes anyone.

**Fast checkpoints:** `Twin ?cm=19` → heavy snow, vehicle route 3.4 min · `?cm=31`
(real forecast lying snow) → severe snow, walk-only 7.3 min, risk high · `?cm=65`
or Snow Lab → all classes closed · `?cm=100` → extreme, risk critical.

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
