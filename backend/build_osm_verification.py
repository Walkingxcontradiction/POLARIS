"""Verify the bundled OpenStreetMap hub list against live OSM and refresh the
responder records (Ski Patrol, fire stations).

Run from ``backend/``:

    python build_osm_verification.py

Writes ``artifacts/osm_verification.json``. The routing graph and the fitted
surrogate are NOT touched: this only records, for every bundled hub, whether
its OSM feature still exists, and lists mapped Ski Patrol / fire-station
records found in and around the study area. OSM is community data: a record
existing confirms only that OSM has it, not that the station is open, staffed
or equipped. None of these responders is added to the road-routing model.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine import FORECAST_LAT, FORECAST_LNG, GulmargEngine, haversine_km  # noqa: E402

ARTIFACTS = HERE / "artifacts"
MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
#: Wider than the study bbox so the nearest mapped fire station can be reported.
WIDE_BBOX = (33.90, 74.20, 34.35, 74.80)


def _overpass(query: str) -> tuple[dict, str]:
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    last = "no mirror tried"
    for url in MIRRORS:
        try:
            req = urllib.request.Request(
                url, data=body, method="POST",
                headers={
                    "User-Agent": "KangriNAV/1.0 (Gulmarg winter-emergency open-data check)",
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
                },
            )
            with urllib.request.urlopen(req, timeout=45) as resp:  # noqa: S310 - public mirrors
                text = resp.read().decode("utf-8", errors="replace")
            if '"elements"' not in text:
                last = f"{url}: non-JSON response"
                continue
            return json.loads(text), url
        except Exception as exc:  # noqa: BLE001 - try the next mirror
            last = f"{url}: {type(exc).__name__}: {exc}"
            time.sleep(1.0)
    raise RuntimeError(last)


def main() -> None:
    eng = GulmargEngine()
    bbox = [float(v) for v in eng.area["bbox"]]
    s, w, n, e = bbox[1], bbox[0], bbox[3], bbox[2]
    hub_ids = []
    hub_way_ids = []
    for h in eng.hubs:
        osm = str(h.get("osm_id") or "")
        if osm.startswith("node/") and osm[5:].isdigit():
            hub_ids.append(int(osm[5:]))
        elif osm.startswith("way/") and osm[4:].isdigit():
            hub_way_ids.append(int(osm[4:]))
    ids = ",".join(str(i) for i in sorted(set(hub_ids)))
    way_ids = ",".join(str(i) for i in sorted(set(hub_way_ids)))
    wide = ",".join(str(v) for v in WIDE_BBOX)
    query = (
        "[out:json][timeout:40];("
        f"node(id:{ids});"
        + (f"way(id:{way_ids});" if way_ids else "")
        + f'nwr["amenity"="fire_station"]({wide});'
        f'nwr["name"~"Ski Patrol|Mountain Rescue",i]({s:.4f},{w:.4f},{n:.4f},{e:.4f});'
        f'nwr["amenity"="ambulance_station"]({s:.4f},{w:.4f},{n:.4f},{e:.4f});'
        f'nwr["emergency"="ambulance_station"]({s:.4f},{w:.4f},{n:.4f},{e:.4f});'
        ");out center tags;"
    )
    data, mirror = _overpass(query)
    elements = data.get("elements") or []
    found_ids = {f"{el.get('type')}/{el.get('id')}" for el in elements
                 if el.get("type") in ("node", "way", "relation")}
    hub_osm_ids = {str(h.get("osm_id") or "") for h in eng.hubs}
    missing = []
    present = 0
    for h in eng.hubs:
        osm = str(h.get("osm_id") or "")
        if osm in found_ids:
            present += 1
        else:
            missing.append({"id": h["id"], "name": h["name"], "type": h["type"], "osm_id": osm})

    responders = []
    seen = set()
    for el in elements:
        if f"{el.get('type')}/{el.get('id')}" in hub_osm_ids:
            continue  # this is one of the bundled hubs, not a responder record
        tags = el.get("tags") or {}
        amenity = tags.get("amenity")
        emergency = tags.get("emergency")
        name = tags.get("name") or ""
        is_fire = amenity == "fire_station"
        is_ski = ("ski patrol" in name.lower()) or ("mountain rescue" in name.lower())
        is_amb = amenity == "ambulance_station" or emergency == "ambulance_station"
        if not (is_fire or is_ski or is_amb):
            continue
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lon is None:
            continue
        osm_id = f"{el.get('type')}/{el.get('id')}"
        if osm_id in seen:
            continue
        seen.add(osm_id)
        rtype = "Fire station" if is_fire else ("Ski Patrol" if is_ski else "Ambulance station")
        within = bool(s <= float(lat) <= n and w <= float(lon) <= e)
        responders.append({
            "id": f"{'fire' if is_fire else 'ski' if is_ski else 'amb'}-{osm_id.replace('/', '-')}",
            "name": name or rtype,
            "type": rtype,
            "lat": round(float(lat), 6),
            "lng": round(float(lon), 6),
            "coordinates": [round(float(lat), 6), round(float(lon), 6)],
            "osm_id": osm_id,
            "osm_url": f"https://www.openstreetmap.org/{osm_id}",
            "within_study_area": within,
            "distance_from_gulmarg_market_km": round(haversine_km(FORECAST_LAT, FORECAST_LNG, float(lat), float(lon)), 1),
            "in_routing_model": False,
            "tags": {k: v for k, v in tags.items() if k in ("operator", "addr:full", "addr:district", "phone", "opening_hours")},
        })
    responders.sort(key=lambda r: (not r["within_study_area"], r["distance_from_gulmarg_market_km"], r["name"]))
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    out = {
        "generated_at_utc": now,
        "retrieved_at_utc": now,
        "source": "OpenStreetMap via Overpass API",
        "mirror_used": mirror,
        "osm_base_timestamp": (data.get("osm3s") or {}).get("timestamp_osm_base"),
        "study_bbox": bbox,
        "hubs_checked": {
            "count": len(eng.hubs),
            "present_in_osm": present,
            "missing_from_osm": missing,
            "checked_at_utc": now,
        },
        "responders": responders,
        "counts": {
            "fire_stations_in_wide_bbox": sum(1 for r in responders if r["type"] == "Fire station"),
            "ski_patrol_within_study_area": sum(1 for r in responders if r["type"] == "Ski Patrol" and r["within_study_area"]),
            "ambulance_stations_within_study_area": sum(1 for r in responders if r["type"] == "Ambulance station" and r["within_study_area"]),
        },
        "note": (
            "OpenStreetMap community data, checked live against the Overpass API at "
            f"{now}. A record being present confirms only that OSM has the feature: it does not "
            "confirm the facility is open, staffed, equipped or operating. Responder records "
            "(Ski Patrol, fire, ambulance) are listed for information and are not part of the "
            "road-routing model or the hospital ranking."
        ),
    }
    (ARTIFACTS / "osm_verification.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"hubs present in OSM: {present}/{len(eng.hubs)}; missing: {len(missing)}")
    for m_ in missing[:10]:
        print("  missing:", m_)
    print(f"responders: {len(responders)}")
    for r in responders:
        print(f"  {r['type']:16s} | {r['name']} | {r['lat']},{r['lng']} | within={r['within_study_area']} | {r['distance_from_gulmarg_market_km']} km")
    print("wrote", ARTIFACTS / "osm_verification.json")


if __name__ == "__main__":
    main()
