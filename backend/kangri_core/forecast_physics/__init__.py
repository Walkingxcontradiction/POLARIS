"""Forecast physics used by Kangri Core's full road-network outlook.

Vendored from the study code so the deployed backend can evaluate a designed
storm without the research repository. See ``_compat`` for provenance.
"""
from .series import BundledSeries, modify_series, storm_snowfall  # noqa: F401
from .downscale import build_elevation_profile  # noqa: F401
from .snowfall import forecast_snowfall_profile  # noqa: F401
