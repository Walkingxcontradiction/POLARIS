"""Vendored forecast physics: constants and a silent logger.

The three modules beside this file (``downscale``, ``phase``, ``snowfall``)
are copied unchanged from the GEOFF study code except for their two imports,
which now point here. They are the same physics the surrogate was trained
against: lapse-rate downscaling across elevation bands, Jennings et al.
(2018) precipitation phase, and temperature-dependent snow-to-liquid ratio.
"""
from __future__ import annotations

import logging

# Constants copied from geoff_config.py (same values the surrogate was trained with).
LAPSE_RATE_C_PER_KM = 6.0
DEWPOINT_LAPSE_C_PER_KM = 2.0
JENNINGS_BIVARIATE = {"a": -10.04, "b": 1.41, "c": 0.09}
JENNINGS_TRIVARIATE = {"a": -12.80, "b": 1.41, "c": 0.09, "d": 0.03}
JENNINGS_PRESSURE_UNIT = "kPa"
ELEVATION_BANDS = (1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500)
SLR_BOUNDS = (6.0, 25.0)
SLR_UNCERTAINTY_FACTOR = (0.65, 1.50)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
