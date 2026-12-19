# Software QA report

## Test programme

| Suite | Location | Kind | Result |
|---|---|---|---|
| Contract, statistics, cross-app consistency (pre-existing) | `backend/tests/test_core.py` | unit + integration | 25 passed, 99 subtests passed |
| Weather ingestion and freshness | `tests/validation/test_weather.py` | unit, boundary (timeouts, bad payloads, missing groups) | 17 passed |
| Snow physics | `test_snow.py` | unit + plausibility | 9 passed |
| Terrain | `test_terrain.py` | unit + boundary (outside DEM) | 6 passed |
| Infrastructure | `test_infrastructure.py` | data integrity | 7 passed |
| Road network | `test_roads.py` | data integrity | 6 passed |
| Routing | `test_routing.py` | integration, regression, boundary | 12 passed |
| Surrogate | `test_surrogate.py` | fidelity, domain enforcement | 5 passed |
| SOS (static check of the phone app source + API) | `test_sos.py` | regression on wording and behaviour | 8 passed |
| Provenance | `test_provenance.py` | integration | 8 passed |
| API end to end | `test_integration.py` | integration, boundary, latency | 12 passed |
| Live APIs (Open-Meteo, METAR) | `-m live` | live | 2 passed, 0 blocked |
| Frontend builds | `vite build` in each app | build | 3/3 ok |

Offline total: **115 passed, 0 failed, 99 subtests passed** (58 s). Live tests skip with a `BLOCKED:` reason when a
source is down, so an outage is never counted as a failure. No assertion was weakened to pass; two first-draft test
errors (a research-gated endpoint called without the research header, and a bound check that ignored 2-decimal
rounding) were corrected in the tests, not the code.

```
cd backend
python -m pytest tests -m "not live"
python -m pytest tests/validation -m live -rs
```

## Performance (local, Python 3.10, Windows)

| Operation | Median |
|---|---|
| Engine load (all artifacts) | 2.5 s, 194 MB RSS |
| `/simulate` point route | 84 ms |
| Full road-network valley run | 140 ms |
| Surrogate prediction | 35 ms |
| Forecast payload (cached live series) | 2 ms |
| Situation (4 places + outlook) | 449 ms |

No bottleneck needed fixing for a single-user demo. The surrogate's speed-up over the network run is only ~4× per call,
which matters for the stress bench (many calls), not for citizens.

## Security

- No API keys or tokens in tracked files; all live sources are keyless. `backend/.env.local` (untracked) holds only the
  Vercel OIDC token.
- `npm audit --omit=dev`: 0 vulnerabilities in all three apps. OSV check of the 7 pinned Python packages: 0 known.
- All outbound requests use HTTPS to fixed hosts with timeouts.
- Artifacts load with `pickle`/`joblib`: safe only because they ship with the repo; never load user-supplied files.
- CORS `*` without credentials: acceptable for a public, read-mostly API.
- Location privacy: the backend logs method, path, status and timing, not request bodies, so coordinates are not logged.
  The twin's share link puts the chosen pin in the URL by design (user-initiated).
- `.vercelignore` now keeps tests, validation data and build scripts out of the deployed function.

## SOS workflow (checked)

GPS: fresh fix (`maximumAge: 0`), high accuracy, 9 s timeout; denied / timeout / unavailable / unsupported / outside
the area each produce a specific message, and a tapped pin is honoured. Added: a warning when accuracy is worse than
250 m or missing. Wording: "SOS is routing only: it does not call, alert or dispatch anyone"; Call 112 and 108 are plain
`tel:` links that open the dialler. No text claims dispatch, alerts, responder availability or open roads (regression test).
Offline: the last situation is cached on the device and shown labelled with its save time.
