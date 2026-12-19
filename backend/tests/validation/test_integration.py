"""End-to-end API integration and boundary tests."""
from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.integration
CIT = {"X-Kangri-Audience": "citizen"}


def test_health(client):
    assert client.get("/v1/health").json()["status"] == "ok"


@pytest.mark.parametrize("body", [
    {"lat": 91, "lng": 74.4}, {"lat": 34.0, "lng": 200}, {"lat": "x", "lng": 74.4},
    {"lng": 74.4}, {"lat": 34.05, "lng": 74.39, "snowfall_cm": -5}, {"lat": 34.05, "lng": 74.39, "snowfall_cm": 1e6},
])
def test_invalid_simulate_inputs_rejected(client, body):
    assert client.post("/v1/simulate", json=body, headers=CIT).status_code == 422


def test_outside_area_is_a_clean_client_error(client):
    r = client.post("/v1/simulate", json={"lat": 28.6, "lng": 77.2, "snowfall_cm": 10}, headers=CIT)
    assert r.status_code in (400, 422) and "outside" in r.text.lower()


def test_extreme_snow_still_returns_a_route(client):
    r = client.post("/v1/simulate", json={"lat": 34.04897, "lng": 74.39212, "snowfall_cm": 300}, headers=CIT)
    assert r.status_code == 200
    j = r.json()
    assert j["route_coords"] and j["snow_eta_min"] > 0


def test_terrain_point_boundary(client):
    r = client.get("/v1/geo/terrain", params={"lat": 34.04897, "lng": 74.39212}, headers=CIT)
    assert r.status_code == 200 and 2500 < r.json()["elevation_m"] < 2800


def test_simulate_latency_budget(client):
    t0 = time.perf_counter()
    for _ in range(3):
        client.post("/v1/simulate", json={"lat": 34.05, "lng": 74.40, "snowfall_cm": 20}, headers=CIT)
    assert (time.perf_counter() - t0) / 3 < 3.0


def test_citizen_cannot_reach_research_endpoints(client):
    assert client.post("/v1/stress", json={}, headers=CIT).status_code in (403, 404)
