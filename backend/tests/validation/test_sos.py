"""SOS workflow: static checks on the citizen app plus API honesty.

The phone UI is React; these tests read its source so a wording or behaviour
regression (e.g. claiming help was dispatched) fails CI without a browser.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[3] / "kangrinav-app" / "src"
SRC = "\n".join(p.read_text(encoding="utf-8") for p in APP.glob("*.js*")) if APP.exists() else ""

pytestmark = pytest.mark.skipif(not SRC, reason="BLOCKED: kangrinav-app sources not present")

FORBIDDEN_CLAIMS = [
    r"help is on (its|the) way", r"rescue (has been|is) dispatched", r"authorities (have been|were) (alerted|notified)",
    r"ambulance (is|has been) (dispatched|on its way)", r"we (have )?(called|alerted|notified)", r"hospital (has been|was) (alerted|notified)",
    r"responders? (are|is) available", r"road is open",
]


def test_no_false_dispatch_claims():
    low = SRC.lower()
    for pat in FORBIDDEN_CLAIMS:
        assert not re.search(pat, low), pat


def test_sos_states_routing_only():
    assert "does not call, alert or dispatch anyone" in SRC


def test_dialler_links_are_plain_tel_links():
    assert 'href="tel:112"' in SRC and 'href="tel:108"' in SRC


def test_gps_requests_fresh_high_accuracy_fix_with_timeout():
    assert re.search(r"enableHighAccuracy:\s*true", SRC)
    assert re.search(r"maximumAge:\s*0", SRC)
    assert re.search(r"timeout:\s*\d{4,5}", SRC)


def test_gps_failure_modes_handled():
    for reason in ('"denied"', '"timeout"', '"unavailable"', '"unsupported"', '"outside"'):
        assert reason in SRC, reason


def test_poor_gps_accuracy_is_flagged():
    assert "GPS_POOR_ACCURACY_M" in SRC and "accuracy is poor" in SRC


def test_offline_cache_labelled():
    assert "cacheSituation" in SRC and "readCachedSituation" in SRC
    assert re.search(r"never passed off as live", SRC)


def test_api_sos_route_says_no_dispatch(engine):
    r = engine.simulate(34.04897, 74.39212, snowfall_cm=20.0, destination="hospital")
    desc = str(r["destination"]).lower() + str(r["disclaimer"]).lower()
    assert "dispatch" not in desc or "no" in desc or "not" in desc
