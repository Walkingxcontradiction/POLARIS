"""Infrastructure records: provenance, status honesty, and responder separation."""
from __future__ import annotations

from collections import Counter


def test_every_hub_has_osm_id_and_unverified_status(engine):
    for h in engine.hubs:
        assert h.get("osm_id", "").split("/")[0] in ("node", "way", "relation")
        assert "unverified" in str(h.get("operational_status", "")).lower()


def test_hubs_inside_study_area(engine):
    for h in engine.hubs:
        assert engine.w <= h["lon"] <= engine.e and engine.s <= h["lat"] <= engine.n


def test_hub_types_and_police_kept_out_of_medical_group(engine):
    c = Counter(h["type"] for h in engine.hubs)
    assert c["Hospital"] >= 1
    for h in engine.hubs:
        if h["type"] == "Police":
            assert h.get("group") != "health"


def test_osm_verification_artifact_present(engine):
    v = engine.osm_verification
    assert v and v["hubs_checked"]["count"] == len(engine.hubs)
    assert v["hubs_checked"]["present_in_osm"] == len(engine.hubs)


def test_responders_informational_unverified_and_not_routed(engine):
    rs = engine.responders_public()
    assert rs
    for r in rs:
        assert r["in_routing_model"] is False
        assert "unverified" in r["operational_status"]
    names = {r["name"] for r in rs}
    assert {"Gulmarg Ski Patrol Office", "Ski Patrol Hut"} <= names


def test_ski_patrol_records_flagged_as_one_site(engine):
    rs = {r["name"]: r for r in engine.responders_public()}
    office = rs["Gulmarg Ski Patrol Office"]
    assert office.get("co_located_with")
    assert office["co_located_with"][0]["distance_m"] < 50


def test_pattan_fire_station_outside_study_area(engine):
    rs = {r["name"]: r for r in engine.responders_public()}
    p = rs["Firestation Pattan"]
    assert p["within_study_area"] is False and 15 < p["distance_from_gulmarg_market_km"] < 25
