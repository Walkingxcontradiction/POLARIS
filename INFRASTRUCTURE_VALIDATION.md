# Infrastructure validation

Source for every record: OpenStreetMap via the Overpass API (mirror maps.mail.ru), OSM base timestamp
2026-12-19T04:49:27Z, artifact `backend/artifacts/osm_verification.json`. Tests: `backend/tests/validation/test_infrastructure.py`.

**Mapped existence is not operational availability.** An OSM record shows that a contributor mapped a feature. No
record below has a confirmed status for staffing, opening hours, beds, specialties or winter access. No official
machine-readable directory of J&K health facilities with coordinates was found that could confirm them.

## Hospital-tagged hubs (9 of 49 hubs; 36 clinics and 4 police posts make up the rest)

| Name | Lat, lng | Elev. m | OSM id | Mapped | Operational |
|---|---|---|---|---|---|
| Sub District Hospital (Tangmarg area) | 34.06323, 74.42656 | 2,139 | node/7668544083 | present | UNVERIFIED |
| Public Health Centre | 34.11602, 74.43405 | 1,905 | node/7668544092 | present | UNVERIFIED; a PHC tagged as hospital |
| St. Joseph's Hospital | 34.20366, 74.35206 | 1,586 | node/6911120372 | present | UNVERIFIED |
| Altaf Nursing Home | 34.20669, 74.34119 | 1,585 | node/6911120378 | present | UNVERIFIED; engine ranks it as a nursing home, not a hospital |
| Sahara Hospital | 34.18702, 74.52711 | 1,597 | node/7668544107 | present | UNVERIFIED |
| District Maternity and Children Hospital | 34.20869, 74.34398 | 1,582 | node/7668544110 | present | UNVERIFIED; specialty not general emergency |
| Masjid Sharief Hospital | 34.20231, 74.36466 | 1,596 | node/7668544129 | present | UNVERIFIED |
| Government Hospital | 34.24464, 74.38006 | 1,582 | node/7668544139 | present | UNVERIFIED |
| The North End Hospital Tapper | 34.20233, 74.51110 | 1,586 | node/12945062441 | present | UNVERIFIED |

All 49 hubs were found in live OSM on 19 Dec 2026 (49/49 present, none missing). Every hub lies inside the study box
and on the drivable graph. Police posts are kept out of the medical ranking (tested).

## Responders (informational only, not in routing or ranking)

| Name | Type | Lat, lng | From Gulmarg Market | In study area | Status |
|---|---|---|---|---|---|
| Gulmarg Ski Patrol Office | Ski patrol | 34.03354, 74.36654 | 2.9 km | yes | mapped; UNVERIFIED; ~15 m from the hut, probably one site |
| Ski Patrol Hut | Ski patrol | 34.03341, 74.36659 | 2.9 km | yes | mapped; UNVERIFIED; ~15 m from the office |
| Firestation Pattan | Fire station | 34.16000, 74.55392 | 19.3 km | no | mapped; UNVERIFIED |
| Fire Service Station | Fire station | 34.29054, 74.62043 | 34.1 km | no | mapped; UNVERIFIED |
| Fire and Emergency Station Safakadal | Fire station | 34.09526, 74.78710 | 36.7 km | no | mapped; UNVERIFIED |
| Fire Service Station | Fire station | 33.99833, 74.79230 | 37.3 km | no | mapped; UNVERIFIED |
| Fire Station Headquarter Srinagar | Fire station | 34.07468, 74.79776 | 37.5 km | no | mapped; UNVERIFIED |

Fix made: the API now returns `operational_status: unverified` for every responder and flags records under 50 m
apart with `co_located_with`, so the two ski patrol ways are not counted as two units.

## Emergency numbers

112 (ERSS, all-India emergency) and 108 (ambulance) are national numbers published by the Government of India; the app
opens the phone dialler with them and does not place or confirm a call.
