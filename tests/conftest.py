"""Shared pytest fixtures.

Every test runs in synthetic data mode, so the suite never touches the network
and is deterministic. The fixtures are session-scoped because the pipeline
takes a second or two and most tests only read from it.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("POLARIS_DATA_MODE", "synthetic")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from polaris.acquisition import SyntheticParams  # noqa: E402
from polaris.geospatial.grid import build_grid  # noqa: E402
from polaris.pipeline import run_pipeline  # noqa: E402


@pytest.fixture(scope="session")
def small_grid():
    """A deliberately small grid, for fast geometry and raster tests."""
    region = config.REGIONS["upper_midwest"]
    return build_grid(region.key, region.bbox, region.projected_crs, 8000.0)


@pytest.fixture(scope="session")
def pipeline():
    """Full synthetic pipeline at a coarse resolution for speed."""
    return run_pipeline(
        region_key="tx_triangle", event_key="uri_2021",
        synthetic_params=SyntheticParams(seed=4242, network_effect=1.0),
        grid_resolution_m=8000.0,
    )


@pytest.fixture(scope="session")
def feature_table(pipeline):
    return pipeline.feature_table


@pytest.fixture(scope="session")
def cv_arrays(feature_table):
    ft = feature_table
    return {
        "y": ft.y(),
        "groups": ft.groups(),
        "rows": ft.frame["row"].to_numpy(),
        "cols": ft.frame["col"].to_numpy(),
    }
