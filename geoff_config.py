"""
G.E.O.F.F. configuration.

Genuinely Elegantly Oriented Forecasting Fellow: an environmental intelligence
and winter emergency decision-support platform for mountain communities.

GEOFF is an expansion of the POLARIS resilience engine, which it reuses for
geospatial gridding, infrastructure graphs, cascade simulation, optimisation
and provenance. This module adds what GEOFF needs on top: the Manali study
area, the multi-agency data-source registry, and the forecasting and
human-impact defaults.

Nothing here performs I/O beyond directory creation.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import config as polaris_config

APP_NAME = "G.E.O.F.F."
APP_LONG_NAME = "Genuinely Elegantly Oriented Forecasting Fellow"
AGENT_NAME = "GEoff"
VERSION = "1.0.0"

TAGLINE = (
    "GEOFF should not simply tell us what the weather is doing. It should help "
    "us understand what the weather means for the people living through it."
)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
GEOFF_DATA = ROOT / "datasets" / "manali"
GEOFF_CACHE = GEOFF_DATA / "cache"
GEOFF_OUTPUTS = ROOT / "outputs" / "geoff"
GEOFF_RESEARCH = ROOT / "research"

for _d in (GEOFF_DATA, GEOFF_CACHE, GEOFF_OUTPUTS):
    _d.mkdir(parents=True, exist_ok=True)

#: The Manali cache as defined at import time. ``GEOFF_DATA``/``GEOFF_CACHE``
#: remain backward-compatible aliases for it; tests that monkeypatch
#: ``GEOFF_CACHE`` to a temporary directory keep working through
#: :func:`area_cache_dir`.
_DEFAULT_MANALI_CACHE = GEOFF_CACHE


def area_data_dir(area_key: str) -> Path:
    """Per-area data root: ``datasets/<area_key>``."""
    if area_key == "manali" and Path(GEOFF_CACHE) != _DEFAULT_MANALI_CACHE:
        # a test or caller redirected the legacy alias; honour it
        return Path(GEOFF_CACHE).parent
    return ROOT / "datasets" / area_key


def area_cache_dir(area_key: str) -> Path:
    """Per-area cache: ``datasets/<area_key>/cache`` (created on demand)."""
    if area_key == "manali" and Path(GEOFF_CACHE) != _DEFAULT_MANALI_CACHE:
        base = Path(GEOFF_CACHE)
    else:
        base = area_data_dir(area_key) / "cache"
    base.mkdir(parents=True, exist_ok=True)
    return base


def shared_cache_dir() -> Path:
    """Area-neutral cache: GHCN inventory/records, request budget, probes."""
    base = ROOT / "datasets" / "shared" / "cache"
    base.mkdir(parents=True, exist_ok=True)
    return base


# ---------------------------------------------------------------------------
# Study area
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StudyArea:
    """A documented geographical study boundary.

    Manali is the initial case study, not a permanent limitation: adding
    another mountain community means adding another StudyArea here, and every
    subsystem reads the boundary from this object rather than hardcoding it.
    """

    key: str
    name: str
    country: str
    admin: str
    #: (west, south, east, north) in EPSG:4326
    bbox: tuple[float, float, float, float]
    #: metric CRS for all distance, area and network computation
    projected_crs: str
    centre: tuple[float, float]
    grid_resolution_m: float
    timezone: str
    elevation_range_m: tuple[float, float]
    boundary_rationale: str = ""
    notes: str = ""
    #: Elevation of the main settlement / valley floor, in metres. This is
    #: what "the valley" means for this area: it keys the nearest forecast
    #: elevation band, road-closure readings and Storm Lab outputs. It is a
    #: real field (not a getattr fallback) because a silent default of
    #: 2 000 m happens to suit Manali and would quietly mis-key Gulmarg.
    reference_elevation_m: float = 2050.0

    @property
    def bbox_str(self) -> str:
        w, s, e, n = self.bbox
        return f"{w}, {s}, {e}, {n}"

    @property
    def width_km(self) -> float:
        from polaris.utilities.geometry import haversine_km

        w, s, e, n = self.bbox
        return float(haversine_km(w, (s + n) / 2, e, (s + n) / 2))

    @property
    def height_km(self) -> float:
        from polaris.utilities.geometry import haversine_km

        w, s, e, n = self.bbox
        return float(haversine_km((w + e) / 2, s, (w + e) / 2, n))

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["width_km"] = round(self.width_km, 1)
        d["height_km"] = round(self.height_km, 1)
        return d


STUDY_AREAS: dict[str, StudyArea] = {
    "manali": StudyArea(
        key="manali",
        name="Manali and the Upper Beas Valley",
        country="India",
        admin="Kullu district, Himachal Pradesh",
        # Chosen to run from below Kullu town up the Beas valley, over the
        # Rohtang corridor and into the head of the Chandra valley at Koksar.
        bbox=(76.95, 32.10, 77.40, 32.45),
        # UTM zone 43N: Manali is at 77.2E, comfortably inside 72E-78E.
        projected_crs="EPSG:32643",
        centre=(77.1892, 32.2396),          # Manali town
        grid_resolution_m=500.0,            # mountain terrain needs fine cells
        timezone="Asia/Kolkata",
        elevation_range_m=(1100.0, 6000.0),
        boundary_rationale=(
            "The boundary extends well beyond Manali town because the question "
            "GEOFF asks is about isolation, and isolation happens on the "
            "corridor rather than in the town. The box runs south to the Kullu "
            "approach, north over the Rohtang corridor to Koksar at the head of "
            "the Chandra valley, and west to the Solang and Dhundi side "
            "valleys. It therefore contains the settlements that lose road "
            "access first, the hospitals they depend on, and the single "
            "highway that connects them."
        ),
        notes=(
            "Roughly 42 km east-west by 39 km north-south. Terrain spans the "
            "valley floor near 1,900 m to peaks above 5,800 m, so elevation "
            "effects dominate every environmental field and no spatially "
            "uniform assumption is defensible here."
        ),
        reference_elevation_m=2050.0,        # Manali town / upper Beas valley floor
    ),
    # Primary case study (research/gulmarg/): Gulmarg, Baramulla district,
    # Jammu & Kashmir. Added 2026-12-16. The default study area is switched
    # to Gulmarg only after the forecast chain is validated there.
    "gulmarg": StudyArea(
        key="gulmarg",
        name="Gulmarg and the Baramulla–Tangmarg Corridor",
        country="India",
        admin="Baramulla district, Jammu and Kashmir",
        # Chosen from the OSM/Overpass probe and place lookups recorded in
        # research/gulmarg/03_gulmarg_research.md: the resort bowl and
        # Apharwat ridge (34.02 N, 74.34 E) lie in the south; the single
        # approach road climbs from Tangmarg (34.06 N, 74.42 E); Kunzer and
        # Baramulla town (district hospital, 34.21 N, 74.34 E) lie north.
        bbox=(74.22, 33.93, 74.54, 34.26),
        # UTM zone 43N: 74.4 E is safely inside 72E-78E.
        projected_crs="EPSG:32643",
        centre=(74.3819, 34.0536),           # Gulmarg town (Open-Meteo geocode)
        grid_resolution_m=500.0,
        timezone="Asia/Kolkata",
        elevation_range_m=(1550.0, 4700.0),  # provisional; DEM stats recorded in 04_dataset_inventory
        boundary_rationale=(
            "The box spans the Pir Panjal crest around Apharwat down the "
            "Gulmarg-Tangmarg approach road to Tangmarg, Kunzer and Baramulla "
            "town. It therefore contains the resort bowl, the high off-road "
            "ridge, the approach road that closes in heavy snow, the PHC / CHC "
            "/ SDH facilities and the district hospital at Baramulla."
        ),
        notes=(
            "About 29.5 km east-west by 36.5 km north-south. Elevation runs "
            "from about 1,580 m at Baramulla to above 4,300 m on the Apharwat "
            "ridge. Reference elevation 2,650 m is Gulmarg town (IMD 42026 "
            "station elevation 2,655 m)."
        ),
        reference_elevation_m=2650.0,        # Gulmarg town / resort bowl
    ),
}

DEFAULT_STUDY_AREA = "manali"


# ---------------------------------------------------------------------------
# Documented historical events for reconstruction
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class HistoricalEvent:
    """A documented event available for hindcast reconstruction.

    ``documented`` records what is publicly reported about the event. GEOFF
    does not treat these descriptions as validation data; they provide the
    window to reconstruct, and the reconstruction is then compared against
    retrieved reanalysis observations.
    """

    key: str
    name: str
    area_key: str
    start: str
    end: str
    lead_in_days: int = 10
    event_type: str = "winter_storm"
    documented: str = ""
    sources: tuple[str, ...] = field(default_factory=tuple)

    @property
    def window(self) -> str:
        return f"{self.start}/{self.end}"


HISTORICAL_EVENTS: dict[str, HistoricalEvent] = {
    "jan_2024_snow": HistoricalEvent(
        key="jan_2024_snow",
        name="January 2024 western-disturbance snowfall, Upper Beas valley",
        area_key="manali",
        start="2024-01-28", end="2024-02-05",
        event_type="heavy_snowfall",
        documented=(
            "A late-January 2024 western disturbance brought the season's first "
            "substantial snowfall to Himachal Pradesh after an unusually dry "
            "December and early January, with snow reported in Manali and "
            "closure of the higher reaches of the valley."
        ),
    ),
    "feb_2024_storm": HistoricalEvent(
        key="feb_2024_storm",
        name="February 2024 snowfall spell, Kullu-Manali",
        area_key="manali",
        start="2024-02-29", end="2024-03-06",
        event_type="heavy_snowfall",
        documented=(
            "Successive western disturbances in late February and early March "
            "2024 produced repeated snowfall over the upper Beas valley."
        ),
    ),
    "jan_2025_cold": HistoricalEvent(
        key="jan_2025_cold",
        name="January 2025 cold spell and snowfall, Himachal Pradesh",
        area_key="manali",
        start="2025-01-10", end="2025-01-20",
        event_type="cold_and_snow",
        documented=(
            "A January 2025 spell combining low temperatures and snowfall over "
            "the Himachal hill districts."
        ),
    ),
    "dec_2023_dry": HistoricalEvent(
        key="dec_2023_dry",
        name="December 2023 snow deficit (negative control)",
        area_key="manali",
        start="2023-12-10", end="2023-12-20",
        event_type="dry_anomaly",
        documented=(
            "A notably dry December 2023 in the western Himalaya with little "
            "snowfall. Included deliberately as a negative control: a system "
            "that predicts heavy snow here is wrong, and the hindcast must be "
            "able to show that."
        ),
    ),
}

DEFAULT_EVENT = "jan_2024_snow"


# ---------------------------------------------------------------------------
# Data access configuration
# ---------------------------------------------------------------------------
DATA_MODE = os.environ.get("GEOFF_DATA_MODE", "auto").strip().lower()
HTTP_TIMEOUT_S = float(os.environ.get("GEOFF_HTTP_TIMEOUT", "60"))
HTTP_RETRIES = int(os.environ.get("GEOFF_HTTP_RETRIES", "2"))
USER_AGENT = f"GEOFF/{VERSION} (research demonstrator; mountain hazard study)"

# Credentials. Absent credentials are never an error; the affected source is
# reported unavailable with that reason, after a live test.
BHOONIDHI_USER = os.environ.get("BHOONIDHI_USERNAME")
BHOONIDHI_PASS = os.environ.get("BHOONIDHI_PASSWORD")
MOSDAC_USER = os.environ.get("MOSDAC_USERNAME")
MOSDAC_PASS = os.environ.get("MOSDAC_PASSWORD")
EARTHDATA_TOKEN = os.environ.get("EARTHDATA_TOKEN")
CDS_API_KEY = os.environ.get("CDSAPI_KEY")

# Endpoints, each verified by a live request in sources/catalogue.py
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_ELEVATION = "https://api.open-meteo.com/v1/elevation"
MPC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
BHOONIDHI_API = "https://bhoonidhi-api.nrsc.gov.in"
BHUVAN_WMS = "https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms"
BHUVAN_OWS = "https://bhuvan-vec3.nrsc.gov.in/bhuvan/ows"
MOSDAC_BASE = "https://mosdac.gov.in"
NOMINATIM = "https://nominatim.openstreetmap.org/search"

# Overpass mirrors, tried in order. The main instance is frequently
# unreachable from restricted networks, so GEOFF carries alternatives and
# records which one answered.
OVERPASS_MIRRORS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
)


# ---------------------------------------------------------------------------
# Forecast configuration
# ---------------------------------------------------------------------------
# Environmental lapse rate for temperature downscaling. The saturated rate is
# used because precipitating Himalayan air masses are close to saturated; the
# dry rate would overstate cooling with height during a storm.
LAPSE_RATE_C_PER_KM = 6.0
DEWPOINT_LAPSE_C_PER_KM = 2.0

#: Jennings et al. (2018) bivariate logistic precipitation-phase coefficients.
#: p(snow) = 1 / (1 + exp(a + b*T_air + c*RH)), T in degC, RH in PERCENT.
#: Published alpha = -10.04, beta = 1.41 degC^-1, gamma = 9 for RH as a
#: fraction, which is 0.09 for RH in percent. Values as published and as
#: reproduced in Jennings & Molotch (2019), HESS 23, 3765.
JENNINGS_BIVARIATE = {"a": -10.04, "b": 1.41, "c": 0.09}

#: Trivariate variant adding surface pressure.
#: UNITS MATTER AND ARE EASY TO GET WRONG. Pressure enters in KILOPASCALS,
#: not hectopascals. Jennings et al. bin surface pressure in kPa (60-70,
#: 70-80, 80-90, 90-105) throughout. Feeding hPa gives d*Ps near 30, which
#: saturates the logistic and returns p(snow) = 0 everywhere. GEOFF's
#: phase module therefore converts hPa to kPa before applying these.
JENNINGS_TRIVARIATE = {"a": -12.80, "b": 1.41, "c": 0.09, "d": 0.03}
JENNINGS_PRESSURE_UNIT = "kPa"

#: Published validation targets from Jennings et al. (2018), used by GEOFF's
#: test suite to check the implementation rather than trust it:
#:   * mean 50% rain-snow air-temperature threshold 1.0 degC, with -0.4 to
#:     2.4 degC spanning 95% of stations;
#:   * 50% threshold by surface-pressure bin: 1.9 degC (60-70 kPa),
#:     1.7 degC (70-80), 1.3 degC (80-90), 0.9 degC (90-105);
#:   * each 10 kPa increase in Ps lowers the 50% threshold by about 0.3 degC.
#: The last is a direct constraint on the ratio d/b: -d/b should be near
#: -0.03 degC per kPa. 0.03/1.41 = 0.0213, so GEOFF reproduces about
#: -0.21 degC per 10 kPa against the reported -0.3, the same sign and order
#: but a weaker sensitivity. This discrepancy is recorded rather than tuned
#: away: the reported figure comes from binned observations and the
#: coefficient from the pooled regression, and GEOFF uses the published
#: coefficient unmodified.
JENNINGS_VALIDATION = {
    "mean_threshold_c": 1.0,
    "threshold_95pct_range_c": (-0.4, 2.4),
    "threshold_by_pressure_bin_c": {
        (60, 70): 1.9, (70, 80): 1.7, (80, 90): 1.3, (90, 105): 0.9,
    },
    "threshold_change_per_10kpa_c": -0.3,
    "bivariate_min_success_rate": 0.687,
    "univariate_min_success_rate": 0.607,
    "source": (
        "Jennings, K. S., Winchell, T. S., Livneh, B. and Molotch, N. P. "
        "(2018). Spatial variation of the rain-snow temperature threshold "
        "across the Northern Hemisphere. Nature Communications 9, 1148. "
        "doi:10.1038/s41467-018-03629-7"
    ),
}

FORECAST_DAYS_DEFAULT = 7
FORECAST_DAYS_MAX = 16
#: Elevation bands used for profile analysis, in metres.
ELEVATION_BANDS = (1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 5500)

#: Snow-to-liquid ratio bounds. SLR varies strongly with temperature; a fixed
#: 10:1 is a common but poor assumption in mountain terrain.
SLR_BOUNDS = (6.0, 25.0)

#: Hazard thresholds. The two cold tiers were originally named "extreme" and
#: "severe", which gave no clue which was worse; they are now ordered plainly.
#: These are planning thresholds for a Himalayan valley, not official warning
#: criteria from any meteorological agency, and GEOFF says so wherever it
#: shows them.
HAZARD_THRESHOLDS = {
    "heavy_snow_24h_cm": 15.0,
    "extreme_snow_24h_cm": 30.0,
    "cold_c": -10.0,              # cold enough to matter for exposure
    "very_cold_c": -15.0,
    "extreme_cold_c": -20.0,      # the worst tier, as the name implies
    "strong_wind_ms": 15.0,
    "gale_wind_ms": 22.0,
    "heavy_rain_24h_mm": 50.0,
    "rapid_melt_c": 6.0,
}

#: Snow-to-liquid ratio uncertainty, as a multiplicative envelope on the
#: temperature-dependent curve rather than the full global SLR range.
#: Sweeping 6:1 to 25:1 regardless of temperature would report a 25:1 upper
#: bound for snow falling at +2 degC, which does not happen. Observed scatter
#: about a temperature-conditioned SLR relationship is roughly a factor of
#: 1.5, so GEOFF reports that envelope and clips it to the global bounds.
SLR_UNCERTAINTY_FACTOR = (0.65, 1.50)


# ---------------------------------------------------------------------------
# Human impact configuration
# ---------------------------------------------------------------------------
#: Road speeds in km/h by OSM class, for clear conditions. These are
#: assumptions appropriate to a mountain highway, not measurements, and they
#: are deliberately lower than plains defaults.
MOUNTAIN_ROAD_SPEEDS_KPH = {
    "motorway": 60.0, "trunk": 50.0, "primary": 40.0, "secondary": 35.0,
    "tertiary": 28.0, "unclassified": 20.0, "residential": 18.0,
    "track": 10.0, "service": 15.0,
}
DEFAULT_ROAD_SPEED_KPH = 22.0

#: Speed multipliers under winter conditions. Assumptions, swept in sensitivity.
WINTER_SPEED_FACTORS = {
    "clear": 1.00,
    "wet": 0.85,
    "light_snow": 0.65,
    "heavy_snow": 0.40,
    "ice": 0.30,
    "closed": 0.0,
}

#: Snow depth at which a road of each class is assumed impassable, in cm.
#: Higher-class roads are cleared first and so tolerate more snow.
ROAD_CLOSURE_SNOW_CM = {
    "motorway": 45.0, "trunk": 40.0, "primary": 35.0, "secondary": 25.0,
    "tertiary": 20.0, "unclassified": 15.0, "residential": 15.0,
    "track": 10.0, "service": 12.0,
}

ESSENTIAL_SERVICE_KINDS = ("hospital", "clinic", "doctors", "pharmacy")
EMERGENCY_SERVICE_KINDS = ("police", "fire_station")

#: Time-to-Essential-Services bands, in minutes. The 60-minute band matters
#: most: it is the conventional benchmark for emergency medical access.
TTES_BANDS_MIN = (15, 30, 60, 120, 240)
TTES_CRITICAL_MIN = 60.0


# ---------------------------------------------------------------------------
# Visual identity
# ---------------------------------------------------------------------------
THEME = {
    "void": "#05080f",
    "bg": "#070b14",
    "panel": "#0b1220",
    "panel_alt": "#111a2b",
    "raised": "#162134",
    "line": "#1d2a40",
    "line_bright": "#2a3b56",
    "text": "#e2eaf7",
    "text_dim": "#93a4bf",
    "muted": "#64748b",
    "ice": "#7fd4e8",
    "cyan": "#2fd9e0",
    "blue": "#4a8cff",
    "deep_blue": "#1e4fa3",
    "amber": "#f0a93c",
    "gold": "#e8c547",
    "red": "#ff5f6d",
    "green": "#3ddc97",
    "violet": "#9b7bff",
    "snow": "#eaf6ff",
}

ELEVATION_COLORSCALE = [
    [0.00, "#13351f"], [0.14, "#2b5a32"], [0.30, "#6b7a3a"],
    [0.46, "#9c8352"], [0.60, "#9a7256"], [0.72, "#8c6b63"],
    [0.84, "#b9b4b2"], [0.93, "#e3e8ee"], [1.00, "#ffffff"],
]
SNOW_COLORSCALE = [
    [0.0, "rgba(10,16,28,0)"], [0.15, "#1e4fa3"], [0.40, "#4a8cff"],
    [0.65, "#7fd4e8"], [0.85, "#cfeaf6"], [1.0, "#ffffff"],
]
HAZARD_COLORSCALE = [
    [0.0, "#0b1220"], [0.25, "#1e4fa3"], [0.5, "#2fd9e0"],
    [0.75, "#f0a93c"], [1.0, "#ff5f6d"],
]


def runtime_summary() -> dict[str, Any]:
    return {
        "app": APP_NAME,
        "version": VERSION,
        "data_mode": DATA_MODE,
        "study_areas": list(STUDY_AREAS),
        "historical_events": list(HISTORICAL_EVENTS),
        "polaris_engine_version": getattr(
            __import__("polaris"), "__version__", "unknown"
        ),
        "credentials_present": {
            "bhoonidhi": bool(BHOONIDHI_USER and BHOONIDHI_PASS),
            "mosdac": bool(MOSDAC_USER and MOSDAC_PASS),
            "earthdata": bool(EARTHDATA_TOKEN),
            "copernicus_cds": bool(CDS_API_KEY),
        },
        "precipitation_phase_method": "Jennings et al. (2018) bivariate logistic",
        "lapse_rate_c_per_km": LAPSE_RATE_C_PER_KM,
    }
