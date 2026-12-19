"""Provenance: every result says where its numbers come from and how fresh they are."""
from __future__ import annotations

import pytest

from kangri_core import freshness as fr

CIT = {"X-Kangri-Audience": "citizen"}


@pytest.mark.integration
def test_forecast_contract_matches_served_source(client):
    j = client.get("/v1/forecast", headers=CIT).json()
    c = j["contract"]["forecast"]
    assert c["source"] == j["source"]
    assert c["status"] == j["data_status"]["forecast"]["status"]
    assert c["is_stale"] == j["is_stale"]


@pytest.mark.integration
def test_forecast_never_labelled_live_when_snapshot(client):
    j = client.get("/v1/forecast", headers=CIT).json()
    if j["source"] == "snapshot":
        assert j["data_status"]["forecast"]["status"] in (fr.CACHED, fr.STALE)
        assert "live" not in (j["label"] or "").lower().split("fetch")[0] or "unavailable" in j["label"].lower()


@pytest.mark.integration
def test_situation_carries_status_and_stale_flag(client):
    j = client.get("/v1/situation", headers=CIT).json()
    if j.get("available") is False:
        pytest.skip("situation unavailable")
    assert "data_status" in j and "is_stale" in j
    assert j["contract"]["forecast"]["status"] in fr.STATUSES


@pytest.mark.integration
@pytest.mark.parametrize("path", ["/v1/forecast", "/v1/hubs", "/v1/meta", "/v1/terrain-grid"])
def test_every_payload_has_contract_with_source_and_time(client, path):
    j = client.get(path, headers=CIT).json()
    c = j["contract"]
    assert c["source"] and c["generated_at_utc"] and c["assumptions"] is not None


def test_status_vocabulary_complete():
    assert set(fr.STATUSES) == {"LIVE", "RECENT", "CACHED", "STALE", "SIMULATED", "UNVERIFIED", "UNAVAILABLE"}
