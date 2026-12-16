"""
POLARIS global configuration.

Single source of truth for paths, study regions, event windows, feature
definitions and run defaults. Nothing in this module performs I/O beyond
directory creation, so it is safe to import from any layer including the
Streamlit presentation layer.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent

DATASETS_DIR = ROOT / "datasets"
RAW_DIR = DATASETS_DIR / "raw"
INTERIM_DIR = DATASETS_DIR / "interim"
PROCESSED_DIR = DATASETS_DIR / "processed"
CACHE_DIR = DATASETS_DIR / "cache"

MODELS_DIR = ROOT / "models"
OUTPUTS_DIR = ROOT / "outputs"
FIGURES_DIR = OUTPUTS_DIR / "figures"
TABLES_DIR = OUTPUTS_DIR / "tables"
RUNS_DIR = OUTPUTS_DIR / "runs"
RESEARCH_DIR = ROOT / "research"
EXPERIMENTS_DIR = ROOT / "experiments"
CONFIGS_DIR = EXPERIMENTS_DIR / "configs"

_ALL_DIRS = [
    DATASETS_DIR, RAW_DIR, INTERIM_DIR, PROCESSED_DIR, CACHE_DIR,
    MODELS_DIR, OUTPUTS_DIR, FIGURES_DIR, TABLES_DIR, RUNS_DIR,
    RESEARCH_DIR, EXPERIMENTS_DIR, CONFIGS_DIR,
]


def ensure_dirs() -> None:
    """Create the on-disk working tree. Idempotent."""
    for d in _ALL_DIRS:
        d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Data access mode
# ---------------------------------------------------------------------------
# POLARIS_DATA_MODE controls the acquisition layer:
#   "auto"      try live providers, fall back to synthetic per-dataset
#   "live"      live providers only; raise if unavailable
#   "synthetic" never touch the network; generate a labelled synthetic scenario
#
# Synthetic products are tagged provenance.is_synthetic = True everywhere and
# the application refuses to describe them as observations.
DATA_MODE = os.environ.get("POLARIS_DATA_MODE", "auto").strip().lower()
NETWORK_TIMEOUT_S = float(os.environ.get("POLARIS_HTTP_TIMEOUT", "30"))
MAX_LIVE_RETRIES = int(os.environ.get("POLARIS_HTTP_RETRIES", "2"))

# Optional credentials. Absent credentials are not an error; the affected
# provider is simply reported unavailable.
EARTHDATA_USER = os.environ.get("EARTHDATA_USERNAME")
EARTHDATA_PASS = os.environ.get("EARTHDATA_PASSWORD")
EARTHDATA_TOKEN = os.environ.get("EARTHDATA_TOKEN")
PC_SAS_TOKEN = os.environ.get("PC_SDK_SUBSCRIPTION_KEY")
CDS_API_KEY = os.environ.get("CDSAPI_KEY")

# Endpoints
PC_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
EARTHDATA_CMR_URL = "https://cmr.earthdata.nasa.gov/stac"
NOAA_STORM_EVENTS_BASE = (
    "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
)
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


# ---------------------------------------------------------------------------
# Study regions
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StudyRegion:
    """A configurable analysis region.

    bbox is (west, south, east, north) in EPSG:4326 decimal degrees.
    projected_crs should be an equal-area or conformal projected CRS suitable
    for metric computation over the region; all distance, area and network
    geometry work happens in this CRS, never in degrees.
    """
    key: str
    name: str
    bbox: tuple[float, float, float, float]
    projected_crs: str
    grid_resolution_m: float = 5000.0
    country: str = ""
    notes: str = ""

    @property
    def centroid(self) -> tuple[float, float]:
        w, s, e, n = self.bbox
        return ((w + e) / 2.0, (s + n) / 2.0)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class WinterEvent:
    """A historical winter event defining the temporal analysis window."""
    key: str
    name: str
    region_key: str
    start: str           # ISO date, inclusive
    end: str             # ISO date, inclusive
    baseline_start: str  # pre-event climatological reference window
    baseline_end: str
    description: str = ""
    references: tuple[str, ...] = field(default_factory=tuple)

    @property
    def window(self) -> str:
        return f"{self.start}/{self.end}"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


REGIONS: dict[str, StudyRegion] = {
    "tx_triangle": StudyRegion(
        key="tx_triangle",
        name="Texas Urban Triangle",
        bbox=(-98.8, 29.2, -96.0, 33.2),
        projected_crs="EPSG:3083",  # NAD83 Texas Centric Albers Equal Area
        grid_resolution_m=5000.0,
        country="United States",
        notes=(
            "Austin to Dallas to Houston corridor. Selected because the "
            "February 2021 cold wave produced a documented multi-sector "
            "infrastructure cascade here, and because NOAA Storm Events, "
            "MODIS, IMERG and OSM coverage are all good."
        ),
    ),
    "upper_midwest": StudyRegion(
        key="upper_midwest",
        name="Upper Midwest (Minneapolis corridor)",
        bbox=(-94.6, 44.2, -92.4, 45.6),
        projected_crs="EPSG:26915",  # UTM 15N
        grid_resolution_m=4000.0,
        country="United States",
        notes="High-snow-climatology contrast region for transferability tests.",
    ),
    "scotland_central": StudyRegion(
        key="scotland_central",
        name="Central Scotland",
        bbox=(-4.6, 55.6, -2.9, 56.4),
        projected_crs="EPSG:27700",  # OSGB36 British National Grid
        grid_resolution_m=2000.0,
        country="United Kingdom",
        notes="Maritime winter regime; tests out-of-climate generalisation.",
    ),
}

EVENTS: dict[str, WinterEvent] = {
    "uri_2021": WinterEvent(
        key="uri_2021",
        name="February 2021 North American cold wave (Winter Storm Uri)",
        region_key="tx_triangle",
        start="2021-02-10",
        end="2021-02-20",
        baseline_start="2021-01-01",
        baseline_end="2021-02-09",
        description=(
            "Severe multi-day cold wave with freezing precipitation across "
            "Texas. Documented cascading failures across electricity "
            "generation, water treatment and road transport."
        ),
        references=(
            "NOAA National Centers for Environmental Information, Storm Events Database",
            "FERC/NERC February 2021 Cold Weather Outages Final Report (2021)",
        ),
    ),
    "midwest_2019": WinterEvent(
        key="midwest_2019",
        name="January 2019 Midwest polar vortex outbreak",
        region_key="upper_midwest",
        start="2019-01-27",
        end="2019-02-03",
        baseline_start="2019-01-01",
        baseline_end="2019-01-26",
        description="Extreme cold outbreak with blowing-snow transport impacts.",
    ),
    "scotland_2021": WinterEvent(
        key="scotland_2021",
        name="Storm Arwen aftermath, Central Scotland (November 2021)",
        region_key="scotland_central",
        start="2021-11-25",
        end="2021-12-03",
        baseline_start="2021-11-01",
        baseline_end="2021-11-24",
        description="Wind-driven network damage with prolonged restoration.",
    ),
}

DEFAULT_REGION = "tx_triangle"
DEFAULT_EVENT = "uri_2021"


# ---------------------------------------------------------------------------
# Feature blocks
# ---------------------------------------------------------------------------
# The experimental design hinges on these three nested feature blocks.
# Model A uses WEATHER only, Model B uses WEATHER + EXPOSURE, Model C adds
# NETWORK. Keeping them declared here (rather than inline in the modelling
# code) is what makes the ablation reproducible.
WEATHER_FEATURES: tuple[str, ...] = (
    "snow_cover_frac_mean",
    "snow_cover_frac_max",
    "snow_cover_change",
    "precip_total_mm",
    "precip_max_hourly_mm",
    "freezing_precip_hours",
    "t2m_min_c",
    "t2m_mean_c",
    "hours_below_zero",
    "freeze_thaw_cycles",
    "wind_speed_max_ms",
    "wind_gust_max_ms",
    "cold_anomaly_vs_baseline_c",
)

EXPOSURE_FEATURES: tuple[str, ...] = (
    "elevation_mean_m",
    "slope_mean_deg",
    "northness",
    "eastness",
    "impervious_frac",
    "forest_frac",
    "road_km",
    "road_km_primary",
    "road_intersection_density",
    "bridge_count",
    "population",
    "population_density",
    "nighttime_lights_mean",
    "facility_count",
    "hospital_count",
    "shelter_count",
    "substation_count",
)

NETWORK_FEATURES: tuple[str, ...] = (
    "edge_betweenness_mean",
    "node_betweenness_max",
    "articulation_node_count",
    "k_edge_connectivity_mean",
    "facility_access_time_min",
    "access_time_degradation_min",
    "fragmentation_impact",
    "civi_mean",
    "civi_max",
    "dependency_in_degree_mean",
)

MODEL_FEATURE_BLOCKS: dict[str, tuple[str, ...]] = {
    "A_weather_only": WEATHER_FEATURES,
    "B_weather_exposure": WEATHER_FEATURES + EXPOSURE_FEATURES,
    "C_polaris_integrated": WEATHER_FEATURES + EXPOSURE_FEATURES + NETWORK_FEATURES,
}

# Reporting-bias probe. Storm Events is a report-based archive, so population
# can predict the *reporting* of an impact rather than the impact itself.
# Model Z isolates that confound and must be reported alongside A/B/C.
CONFOUND_PROBE_FEATURES: tuple[str, ...] = (
    "population",
    "population_density",
    "nighttime_lights_mean",
)
MODEL_FEATURE_BLOCKS["Z_exposure_confound_probe"] = CONFOUND_PROBE_FEATURES

TARGET_COLUMN = "disruption"
TARGET_INTENSITY_COLUMN = "disruption_intensity"


# ---------------------------------------------------------------------------
# Run defaults
# ---------------------------------------------------------------------------
RANDOM_SEED = 20261212
N_SPATIAL_FOLDS = 5
SPATIAL_BLOCK_SIZE_CELLS = 6      # side length of a CV block, in grid cells
SPATIAL_BUFFER_CELLS = 1          # exclusion buffer between train and test
N_BOOTSTRAP = 400                 # paired bootstrap resamples for CIs
CALIBRATION_BINS = 10
OPERATING_THRESHOLD_MODE = "f1"   # how the decision threshold is chosen

CIVI_WEIGHTS = {
    "hazard": 0.25,
    "criticality": 0.25,
    "fragmentation": 0.25,
    "accessibility": 0.25,
}

CASCADE_DEFAULTS = {
    "fragility_threshold": 0.62,
    "dependency_loss_tolerance": 0.5,
    "capacity_overload_factor": 1.25,
    "max_generations": 25,
}

OPTIMISATION_DEFAULTS = {
    "coverage_radius_min": 30.0,
    "n_facilities": 8,
    "fairness_weight": 0.3,
    "demand_scenarios": 40,
}

# Visual identity (dark scientific interface, per design brief)
THEME = {
    "bg": "#070b14",
    "panel": "#0d1626",
    "panel_alt": "#131f33",
    "grid": "#1d2b42",
    "text": "#dce6f5",
    "muted": "#7d8ca6",
    "cyan": "#2fd9e0",
    "blue": "#4a8cff",
    "amber": "#f0a93c",
    "red": "#ff5f6d",
    "green": "#3ddc97",
    "violet": "#9b7bff",
}

SEQUENTIAL_COLORSCALE = [
    [0.00, "#070b14"],
    [0.20, "#102a43"],
    [0.40, "#1b4a72"],
    [0.60, "#2f7fa8"],
    [0.80, "#59c2d4"],
    [1.00, "#d8f6fb"],
]

DIVERGING_COLORSCALE = [
    [0.00, "#2fd9e0"],
    [0.50, "#131f33"],
    [1.00, "#f0a93c"],
]


def runtime_summary() -> dict[str, Any]:
    """Machine-readable snapshot of configuration, embedded in run manifests."""
    return {
        "data_mode": DATA_MODE,
        "random_seed": RANDOM_SEED,
        "n_spatial_folds": N_SPATIAL_FOLDS,
        "spatial_block_size_cells": SPATIAL_BLOCK_SIZE_CELLS,
        "spatial_buffer_cells": SPATIAL_BUFFER_CELLS,
        "n_bootstrap": N_BOOTSTRAP,
        "civi_weights": dict(CIVI_WEIGHTS),
        "cascade_defaults": dict(CASCADE_DEFAULTS),
        "optimisation_defaults": dict(OPTIMISATION_DEFAULTS),
        "credentials_present": {
            "earthdata": bool(EARTHDATA_TOKEN or (EARTHDATA_USER and EARTHDATA_PASS)),
            "planetary_computer": bool(PC_SAS_TOKEN),
            "copernicus_cds": bool(CDS_API_KEY),
        },
    }


ensure_dirs()
