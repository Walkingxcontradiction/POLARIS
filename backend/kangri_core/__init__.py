"""Kangri Core: the one shared winter-emergency intelligence engine.

Both front ends read from this package, directly or through the FastAPI layer
in ``main.py``:

* **KangriLAB** (research) calls the surrogate, the stress bench, the model
  evaluation and the geospatial / impact services.
* **KangriNAV** (citizens) calls the situation, the point simulator, the
  outlook and the forecast.

Nothing in here is a second implementation of a model: every module wraps the
single ``GulmargEngine`` loaded from ``artifacts/`` so there is exactly one
place a prediction comes from. Modules add what the raw engine does not carry:
provenance, versioning, caching, reproducible scenario records and the
contract catalogue.
"""
from __future__ import annotations

CORE_NAME = "Kangri Core"
CORE_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0"
SCHEMA_ID = f"kangri-core/{SCHEMA_VERSION}"
API_PREFIX = "/v1"

__all__ = ["CORE_NAME", "CORE_VERSION", "SCHEMA_VERSION", "SCHEMA_ID", "API_PREFIX"]
