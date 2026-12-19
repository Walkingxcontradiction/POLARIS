# Road network and routing validation

Tests: `backend/tests/validation/test_roads.py`, `test_routing.py`; experiment E6 in
`backend/validation/run_validation.py`.

## Network integrity (loaded graph)

| Check | Result |
|---|---|
| Nodes / edges / drivable edges | 54,855 / 55,248 / 49,341; 1,466.6 km |
| Self-loops, duplicate edges, zero or non-finite weights | none |
| Edge length vs straight line | never shorter (min ratio 0.989 within rounding) |
| Implied clear-road speed | 10–50 km/h, within the mountain speed table |
| Drivable graph connectivity | 1 component (the meta.json warning of 52 components was stale and is now replaced at load) |
| Hubs on the drivable graph | 49/49 |
| Closure thresholds | ordered motorway 45 cm ≥ trunk 40 ≥ primary 35 ≥ secondary 25 ≥ tertiary 20 ≥ track 10 |

## Four levels of "accessible", kept apart

1. **Mapped road:** present in OSM. Says nothing about today's condition.
2. **Modelled accessible route:** a road class below KangriNAV's closure threshold at the chosen depth. SIMULATED.
3. **Independently verified road condition:** none available. No machine-readable closure or traffic feed was found
   for the area; the twin links the J&K Traffic Police advisory page (trafficpolice.jk.gov.in/advisory.html) for people to read.
4. **Confirmed current closure:** none available.

OSM tracks are used only as walked foot approaches, never as vehicle routes.

## Controlled experiments (E6, PASS)

ETA to the nearest mapped facility, 0–100 cm lying snow in 5 cm steps:

| Place | 0 cm | 20 cm | 40 cm | 100 cm |
|---|---|---|---|---|
| Gulmarg Market | 1.8 | 7.3 | 7.3 | 7.3 min |
| Gondola Phase 1 | 1.4 | 10.2 | 10.2 | 10.2 min |
| Tangmarg Road Hairpins | 6.3 | 16.2 | 78.1 | 78.1 min |
| Apharwat Ridge | 779 | 875 | 875 | 875 min |

- ETA never decreases as snow deepens (0 violations across 84 runs).
- Snow never makes a trip faster than clear roads.
- Moving the pin by ~30 m changes ETA by a median 0.5 min, p95 2.3 min, max 2.6 min (24 trials).
- SOS (`destination=hospital`) always ends at a Hospital-type record (12/12).
- With chains, no trip is ever slower than without (24 place/depth pairs).
- Points outside the study area are rejected; route geometry has no jumps.

**Limitation found:** ETAs plateau once a road class closes because walking over snow is a constant 3 km/h at any
depth. Real wading speed falls with depth, so deep-snow ETAs are optimistic. Not changed: no calibrated relation for
this terrain was available, and inventing one would be worse than labelling the constant.

## Ranking

Hospital ranking is a score of modelled time plus a walk-only penalty; it is labelled "simulation, not medical advice"
in every response, police posts are excluded, and nursing homes are ranked below hospitals. No capacity, specialty or
availability data enters it, so it is not triage.
