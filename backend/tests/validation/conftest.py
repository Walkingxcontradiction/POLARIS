"""Shared fixtures for the KangriNAV validation suite.

Offline by default: the live Open-Meteo / METAR fetch is disabled so results
do not depend on the network. Tests marked ``live`` talk to public APIs and
*skip* (reported as BLOCKED) when the source cannot be reached, so an outage
is never counted as a failure. Run them with ``-m live``; deselect with
``-m "not live"``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
os.environ.setdefault("KANGRI_LIVE_WEATHER", "0")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: needs a public network API; skipped as BLOCKED if unreachable")
    config.addinivalue_line("markers", "integration: exercises the HTTP API end to end")


@pytest.fixture(scope="session")
def engine():
    from engine import GulmargEngine

    return GulmargEngine()


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as c:
        yield c


def blocked(reason: str):
    pytest.skip(f"BLOCKED: {reason}")
