"""Multi-agency Earth observation source catalogue.

Two rules shape this module.

**Nothing is reported as connected unless it was tested.** Every source
carries a ``probe`` describing a real request. :func:`probe_source` issues it
and records the HTTP status, latency and outcome. The Data Observatory shows
those results, and a source that was never probed shows as ``unknown``, not as
available. A 401 is reported as "reachable, credentials required", which is a
genuinely different fact from "unreachable", and GEOFF distinguishes them.

**Access reality is recorded, not assumed.** Several Indian sources require
registration, some offer only a web ordering interface, and some are blocked
from restricted networks. Each is written down per source rather than glossed
as "available".
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Literal

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger

log = get_logger("geoff.sources.catalogue")

SourceStatus = Literal[
    "unknown", "available", "auth_required", "unreachable",
    "manual_only", "rate_limited", "error",
]

#: Human-readable meaning of each status, shown in the Data Observatory.
STATUS_MEANING: dict[str, str] = {
    "unknown": "Not yet tested in this session. No claim is made either way.",
    "available": "A live request succeeded from this machine.",
    "auth_required": (
        "The endpoint answered but refused without credentials. The service "
        "exists and is reachable; GEOFF simply has no account configured."
    ),
    "unreachable": (
        "No response from this machine. This may be the service, the network "
        "or a firewall, and GEOFF cannot tell which."
    ),
    "manual_only": (
        "No programmatic API for this product. Access is through a web portal "
        "with registration and manual ordering, so GEOFF documents it but "
        "cannot retrieve it automatically."
    ),
    "rate_limited": "The endpoint answered with a rate limit. Retry later.",
    "error": "The request failed in an unexpected way; see the recorded detail.",
}


@dataclass
class DataSource:
    """One catalogued source, with everything the directive requires recorded."""

    key: str
    agency: str
    country: str
    name: str
    description: str
    variables: list[str] = field(default_factory=list)
    units: str = ""
    spatial_resolution: str = "unknown"
    temporal_resolution: str = "unknown"
    temporal_coverage: str = "unknown"
    geographic_coverage: str = "unknown"
    licence: str = "unknown"
    access_method: str = "unknown"
    access_restrictions: str = ""
    endpoint: str = ""
    documentation: str = ""
    citation: str = ""
    #: a real request GEOFF can issue to test reachability
    probe_url: str | None = None
    probe_method: str = "GET"
    probe_body: dict[str, Any] | None = None
    #: what GEOFF actually does with this source
    used_for: str = ""
    integration: Literal[
        "retrieval", "discovery", "documented", "planned", "in use"
    ] = "documented"
    limitations: list[str] = field(default_factory=list)
    #: filled in by probe_source
    status: SourceStatus = "unknown"
    status_detail: str = ""
    last_probe_utc: str | None = None
    latency_ms: float | None = None
    http_code: int | None = None

    def to_row(self) -> dict[str, Any]:
        return {
            "source": self.key,
            "agency": self.agency,
            "country": self.country,
            "name": self.name,
            "status": self.status,
            "integration": self.integration,
            "spatial_res": self.spatial_resolution,
            "temporal_res": self.temporal_resolution,
            "licence": self.licence[:48],
            "access": self.access_method,
            "http": self.http_code,
            "latency_ms": round(self.latency_ms) if self.latency_ms else None,
            "last_tested": self.last_probe_utc or "never",
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------
_MANALI_BBOX = gcfg.STUDY_AREAS["manali"].bbox
_MPC_SEARCH_BODY = {
    "collections": ["cop-dem-glo-30"],
    "bbox": list(_MANALI_BBOX),
    "limit": 1,
}

SOURCE_CATALOGUE: dict[str, DataSource] = {}


def _add(src: DataSource) -> None:
    SOURCE_CATALOGUE[src.key] = src


# -- ISRO and Indian sources ------------------------------------------------
_add(DataSource(
    key="isro_bhoonidhi",
    agency="NRSC / ISRO",
    country="India",
    name="Bhoonidhi satellite data archive (STAC API)",
    description=(
        "ISRO's Earth observation data hub. Catalogues IRS missions back to "
        "1988 plus regional distribution of Sentinel and Landsat, and since "
        "2026 the NISAR S-SAR daily collections. Exposes a REST API with a "
        "STAC catalogue interface for search and open-data download."
    ),
    variables=["ResourceSat-2/2A LISS-3, LISS-4, AWiFS", "CartoSat-1/2S/3",
               "EOS-04 SAR", "EOS-06 OCM", "RISAT", "NISAR S-SAR", "CartoDEM"],
    spatial_resolution="0.45 m (CartoSat-3) to 56 m (AWiFS); CartoDEM 30 m",
    temporal_resolution="mission dependent; fresh acquisitions added daily",
    temporal_coverage="1988 to present",
    geographic_coverage="India and surroundings",
    licence=(
        "Indian National Geospatial Policy 2022 / ISRO data policy. Open data "
        "free after registration; priced products via proforma invoice."
    ),
    access_method="REST API with STAC search, token auth; also web Browse & Order",
    access_restrictions=(
        "Registered Bhoonidhi account required. API access must additionally be "
        "enabled by contacting bhoonidhi@nrsc.gov.in. Set BHOONIDHI_USERNAME "
        "and BHOONIDHI_PASSWORD to enable retrieval in GEOFF."
    ),
    endpoint=f"{gcfg.BHOONIDHI_API}/data/collections",
    documentation="https://bhoonidhi.nrsc.gov.in/bhoonidhi-api/",
    citation="National Remote Sensing Centre, ISRO. Bhoonidhi data portal.",
    probe_url=f"{gcfg.BHOONIDHI_API}/data/collections",
    used_for=(
        "Indian high-resolution optical and SAR imagery over the study area, "
        "and CartoDEM as an independent terrain cross-check."
    ),
    integration="retrieval",
    limitations=[
        "API access is gated twice: a registered account, then explicit "
        "enablement by NRSC. GEOFF cannot provision either.",
        "Open-data holdings are a subset of the catalogue; much CartoSat and "
        "RISAT data is priced, so an entry in the catalogue does not imply a "
        "free download.",
        "Coverage is India-centric, so this source does not generalise when "
        "GEOFF is transferred to a non-Indian mountain community.",
    ],
))

_add(DataSource(
    key="isro_bhuvan",
    agency="NRSC / ISRO",
    country="India",
    name="Bhuvan geoportal OGC services (WMS / WMTS / WFS)",
    description=(
        "ISRO's national geoportal. Serves thematic layers over India as OGC "
        "web services: land use and land cover at 1:50,000 and 1:250,000, "
        "geomorphology, lineaments, water bodies, flood hazard, and glacial "
        "lakes and water bodies for the Indian Himalayan region."
    ),
    variables=["LULC 50K/250K", "geomorphology", "water bodies",
               "flood hazard", "glacial lakes (Himalayan)", "wasteland"],
    spatial_resolution="thematic vector at 1:50,000 and 1:250,000",
    temporal_resolution="periodic thematic updates",
    temporal_coverage="varies by theme",
    geographic_coverage="India",
    licence="NRSC/ISRO terms; free viewing, registration for downloads",
    access_method="OGC WMS/WMTS/WFS; registration for bulk download",
    access_restrictions=(
        "No key needed for WMS viewing. Downloads of satellite products up to "
        "LISS-III resolution require a free registered account."
    ),
    endpoint=gcfg.BHUVAN_WMS,
    documentation="https://bhuvan.nrsc.gov.in/wiki/index.php/How_to_use_WMS_services",
    citation="Bhuvan, National Remote Sensing Centre, ISRO.",
    probe_url=f"{gcfg.BHUVAN_WMS}?service=WMS&request=GetCapabilities",
    used_for=(
        "Glacial lake inventory and LULC context for the Himalayan study area, "
        "as a WMS overlay in the digital twin."
    ),
    integration="discovery",
    limitations=[
        "The service is frequently unreachable from networks outside India, "
        "which GEOFF reports from a live probe rather than assuming.",
        "An independent 2026 survey of roughly 8,900 Bhuvan WMS layers found "
        "no SAR or EOS layers, and its WMTS GetCapabilities returned HTTP 400, "
        "so the OGC surface is narrower than the portal implies.",
        "WMS returns rendered images, not values, so it supports visual "
        "context only and cannot feed a numerical model.",
    ],
))

_add(DataSource(
    key="isro_mosdac",
    agency="SAC / ISRO",
    country="India",
    name="MOSDAC meteorological and oceanographic archive",
    description=(
        "ISRO's Space Applications Centre archive for INSAT-3D, 3DR and 3DS "
        "and related missions. Relevant geophysical products include snow "
        "cover, snow depth, quantitative precipitation estimation, outgoing "
        "longwave radiation and GSMaP-ISRO rainfall, plus automatic weather "
        "station and Doppler radar holdings."
    ),
    variables=["snow cover", "snow depth", "quantitative precipitation estimate",
               "GSMaP-ISRO rain", "OLR", "AWS in-situ", "DWR radar"],
    spatial_resolution="INSAT imager 1 km visible, 4 km thermal",
    temporal_resolution="INSAT-3D/3DR half-hourly over the Indian sector",
    temporal_coverage="2013 to present for INSAT-3D",
    geographic_coverage="Indian sector of the geostationary disc",
    licence="MOSDAC data access policy; open products free after registration",
    access_method="Python data-download API with account credentials; SFTP; web ordering",
    access_restrictions=(
        "MOSDAC account required for the download API, plus a datasetId per "
        "product. Set MOSDAC_USERNAME and MOSDAC_PASSWORD to enable."
    ),
    endpoint=f"{gcfg.MOSDAC_BASE}/",
    documentation="https://mosdac.gov.in/node/2070",
    citation="MOSDAC, Space Applications Centre, ISRO.",
    probe_url=f"{gcfg.MOSDAC_BASE}/",
    used_for=(
        "INSAT-3DR snow cover and snow depth as an independent, "
        "high-cadence cross-check on the optical snow record."
    ),
    integration="documented",
    limitations=[
        "Geostationary thermal resolution near 4 km is far coarser than the "
        "500 m analysis grid, so INSAT products provide regional context "
        "rather than valley-scale detail.",
        "The download API is a credentialed per-dataset workflow rather than a "
        "spatial query service, so it does not support on-the-fly subsetting "
        "to a small mountain bounding box.",
    ],
))

_add(DataSource(
    key="isro_cartodem",
    agency="NRSC / ISRO",
    country="India",
    name="CartoDEM national digital elevation model",
    description=(
        "Cartosat-1 stereo-derived DEM for India, distributed through "
        "Bhoonidhi as CartoSat-1_PAN_CartoDEM_30m and finer products."
    ),
    variables=["elevation"],
    units="metres",
    spatial_resolution="30 m, with finer products for some areas",
    temporal_resolution="static",
    temporal_coverage="Cartosat-1 era onwards",
    geographic_coverage="India",
    licence="ISRO data policy; open after registration",
    access_method="Bhoonidhi portal and API",
    access_restrictions="Registered Bhoonidhi account; API enablement by NRSC",
    endpoint=f"{gcfg.BHOONIDHI_API}/data/collections",
    citation="CartoDEM, National Remote Sensing Centre, ISRO.",
    used_for=(
        "An independent Indian terrain source for cross-validating the "
        "Copernicus DEM used by the digital twin."
    ),
    integration="documented",
    limitations=[
        "Requires the same gated Bhoonidhi access as the rest of the archive, "
        "so GEOFF uses Copernicus DEM GLO-30 as its working terrain and "
        "documents CartoDEM as the cross-check it would prefer.",
    ],
))

# -- NASA -------------------------------------------------------------------
_add(DataSource(
    key="nasa_modis_snow",
    agency="NASA LP DAAC (via Microsoft Planetary Computer)",
    country="United States",
    name="MODIS snow cover daily (MOD10A1 / MYD10A1 v061)",
    description=(
        "Daily NDSI snow cover from Terra (MOD10A1) and Aqua (MYD10A1). Two "
        "platforms give two observations a day, which matters in mountain "
        "terrain where a single overpass is often clouded out."
    ),
    variables=["NDSI_Snow_Cover"],
    units="percent (0-100), values above 100 are flags",
    spatial_resolution="500 m",
    temporal_resolution="daily per platform",
    temporal_coverage="2000 (Terra) and 2002 (Aqua) to present",
    geographic_coverage="global, sinusoidal tiles; h24v05 covers Himachal Pradesh",
    licence="NASA open data, public domain",
    access_method="STAC search and signed COG read via Planetary Computer",
    access_restrictions="None for the Planetary Computer mirror",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation=(
        "Hall, D. K. and Riggs, G. A. MODIS/Terra and MODIS/Aqua Snow Cover "
        "Daily L3 Global 500m SIN Grid, Version 61. NSIDC."
    ),
    probe_url=f"{gcfg.MPC_STAC}/collections/modis-10A1-061",
    used_for="Observed snow cover for hindcast validation and twin overlays.",
    integration="retrieval",
    limitations=[
        "Optical: cloud obscures the surface during the storms of interest, so "
        "the observation record is sparsest exactly when it matters most.",
        "500 m cells straddle steep valley walls, mixing shaded and sunlit "
        "slopes with very different snow states.",
        "NDSI detection degrades under forest canopy and in deep terrain "
        "shadow, both common in the Beas valley.",
    ],
))

_add(DataSource(
    key="nasa_nasadem",
    agency="NASA / USGS (via Microsoft Planetary Computer)",
    country="United States",
    name="NASADEM merged SRTM elevation",
    description=(
        "Reprocessed SRTM elevation with improved void filling, merged with "
        "ASTER GDEM and other sources."
    ),
    variables=["elevation"],
    units="metres",
    spatial_resolution="30 m (1 arc-second)",
    temporal_resolution="static, 2000 acquisition epoch",
    temporal_coverage="2000",
    geographic_coverage="56S to 60N",
    licence="NASA open data, public domain",
    access_method="STAC and signed COG read",
    access_restrictions="None",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation="NASA JPL. NASADEM Merged DEM Global 1 arc second.",
    probe_url=f"{gcfg.MPC_STAC}/collections/nasadem",
    used_for="Independent terrain cross-check against Copernicus DEM.",
    integration="retrieval",
    limitations=[
        "SRTM C-band penetrates snow and canopy differently from the X-band "
        "and optical sources it is compared with, so differences against "
        "Copernicus DEM are not purely error.",
        "A 2000 epoch predates two decades of road building in the valley.",
    ],
))

_add(DataSource(
    key="nasa_gpm_imerg",
    agency="NASA GES DISC (via Microsoft Planetary Computer)",
    country="United States",
    name="GPM IMERG precipitation",
    description="Multi-satellite half-hourly precipitation estimates.",
    variables=["precipitationCal"],
    units="mm/hour",
    spatial_resolution="0.1 degree, about 11 km",
    temporal_resolution="30 minutes",
    temporal_coverage="2000 to present",
    geographic_coverage="60N to 60S",
    licence="NASA open data, public domain",
    access_method="STAC where mirrored; otherwise GES DISC with Earthdata login",
    access_restrictions="Earthdata credentials for the authoritative archive",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation="Huffman, G. J. et al. GPM IMERG Final Precipitation L3. NASA GES DISC.",
    probe_url=f"{gcfg.MPC_STAC}/collections/gpm-imerg-hhr",
    used_for="Regional precipitation context where available.",
    integration="discovery",
    limitations=[
        "Satellite precipitation retrieval is least skilful for frozen "
        "precipitation over snow-covered mountains, which is this study's "
        "entire regime. IMERG is therefore context, not ground truth.",
        "An 11 km grid cannot resolve the orographic gradients of a valley "
        "40 km across that spans 4 km of relief.",
    ],
))

_add(DataSource(
    key="nasa_viirs",
    agency="NASA LAADS DAAC",
    country="United States",
    name="VIIRS day/night band and snow products",
    description=(
        "VIIRS nighttime lights and snow products at 375 to 750 m."
    ),
    variables=["DNB radiance", "VNP10A1 snow cover"],
    spatial_resolution="375 m to 750 m",
    temporal_resolution="daily",
    temporal_coverage="2012 to present",
    geographic_coverage="global",
    licence="NASA open data, public domain",
    access_method="LAADS DAAC with Earthdata authentication; HDF5 tiles",
    access_restrictions="Earthdata login required; tile-level HDF5 workflow",
    endpoint="https://ladsweb.modaps.eosdis.nasa.gov/",
    citation="Roman, M. O. et al. NASA's Black Marble nighttime lights product suite.",
    used_for=(
        "Documented as an outage proxy. Not retrieved: the authenticated "
        "tile-level HDF5 workflow is not implemented, and shipping an "
        "untested path would risk presenting unverified data as observation."
    ),
    integration="documented",
    limitations=[
        "Nighttime radiance change is an indirect and heavily confounded "
        "proxy for power outage, affected by snow albedo, moonlight and cloud.",
    ],
))

# -- ESA and Copernicus -----------------------------------------------------
_add(DataSource(
    key="esa_copernicus_dem",
    agency="ESA Copernicus (via Microsoft Planetary Computer)",
    country="European Union",
    name="Copernicus DEM GLO-30",
    description=(
        "Global 30 m digital surface model derived from TanDEM-X. GEOFF's "
        "primary terrain source and the geometric basis of the digital twin."
    ),
    variables=["elevation"],
    units="metres above EGM2008 geoid",
    spatial_resolution="30 m",
    temporal_resolution="static",
    temporal_coverage="2011-2015 acquisition epoch",
    geographic_coverage="global",
    licence="Copernicus DEM licence; free for any use with attribution",
    access_method="STAC search and signed COG windowed read",
    access_restrictions="None",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation="European Space Agency. Copernicus DEM GLO-30.",
    probe_url=f"{gcfg.MPC_STAC}/collections/cop-dem-glo-30",
    probe_method="GET",
    used_for=(
        "Terrain mesh for the digital twin, slope and aspect, elevation "
        "downscaling of temperature, and the elevation profiles throughout."
    ),
    integration="retrieval",
    limitations=[
        "A surface model, not bare earth: canopy and buildings bias elevation "
        "upward, and in high terrain the snowpack of the acquisition epoch is "
        "included in the surface.",
        "Steep Himalayan slopes are where radar DEMs are least accurate, with "
        "layover and shadow in the source interferometry.",
    ],
))

_add(DataSource(
    key="esa_sentinel2",
    agency="ESA Copernicus (via Microsoft Planetary Computer)",
    country="European Union",
    name="Sentinel-2 Level-2A surface reflectance",
    description="10 m multispectral optical imagery with atmospheric correction.",
    variables=["B02", "B03", "B04", "B08", "B11", "SCL"],
    spatial_resolution="10 m to 20 m by band",
    temporal_resolution="5 day repeat with two satellites",
    temporal_coverage="2015 to present",
    geographic_coverage="global land",
    licence="Copernicus open access; attribution required",
    access_method="STAC search and signed COG read",
    access_restrictions="None",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation="European Space Agency. Copernicus Sentinel-2 mission.",
    probe_url=f"{gcfg.MPC_STAC}/collections/sentinel-2-l2a",
    used_for=(
        "True-colour and false-colour basemap imagery for the digital twin, "
        "with acquisition date and cloud cover shown."
    ),
    integration="retrieval",
    limitations=[
        "Optical imagery is unusable under the cloud that accompanies a "
        "western disturbance, so the clearest scenes are systematically the "
        "least representative of storm conditions.",
        "Deep terrain shadow in winter, when the sun is low over a steep "
        "north-south valley, leaves parts of the scene unusable.",
    ],
))

_add(DataSource(
    key="esa_sentinel1",
    agency="ESA Copernicus (via Microsoft Planetary Computer)",
    country="European Union",
    name="Sentinel-1 synthetic aperture radar (GRD)",
    description=(
        "C-band SAR backscatter. Radar sees through cloud, which is why it "
        "matters here: it is the only imagery that can observe the valley "
        "during the storms GEOFF studies."
    ),
    variables=["vv", "vh"],
    units="backscatter (DN, requires calibration to sigma0)",
    spatial_resolution="10 m",
    temporal_resolution="6 to 12 day repeat",
    temporal_coverage="2014 to present",
    geographic_coverage="global",
    licence="Copernicus open access; attribution required",
    access_method="STAC search and signed COG read",
    access_restrictions="None",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation="European Space Agency. Copernicus Sentinel-1 mission.",
    probe_url=f"{gcfg.MPC_STAC}/collections/sentinel-1-grd",
    used_for=(
        "Cloud-independent scene discovery during storm windows, shown with "
        "acquisition dates in the Earth observation view."
    ),
    integration="discovery",
    limitations=[
        "GEOFF performs discovery only. A defensible wet-snow retrieval needs "
        "radiometric terrain correction and a dry-snow reference scene, "
        "neither of which is implemented, so no numerical product is derived.",
        "Mountain SAR suffers severe layover and shadow; uncorrected "
        "backscatter over this terrain would be misleading.",
        "A 6 to 12 day repeat frequently misses a 3 day storm entirely.",
    ],
))

_add(DataSource(
    key="esa_worldcover",
    agency="ESA (via Microsoft Planetary Computer)",
    country="European Union",
    name="ESA WorldCover 10 m land cover",
    description="Global 10 m land cover classification for 2020 and 2021.",
    variables=["land cover class"],
    spatial_resolution="10 m",
    temporal_resolution="annual, 2020 and 2021",
    temporal_coverage="2020, 2021",
    geographic_coverage="global",
    licence="CC BY 4.0",
    access_method="STAC search and signed COG read",
    access_restrictions="None",
    endpoint=f"{gcfg.MPC_STAC}/search",
    citation="Zanaga, D. et al. ESA WorldCover 10 m 2021 v200.",
    probe_url=f"{gcfg.MPC_STAC}/collections/esa-worldcover",
    used_for=(
        "Forest, built-up, bare and permanent snow and ice fractions for "
        "terrain colouring in the twin and for exposure features."
    ),
    integration="retrieval",
    limitations=[
        "An annual composite cannot represent seasonal snow, so the "
        "permanent snow and ice class is a climatological statement rather "
        "than an observation of any particular winter.",
    ],
))

_add(DataSource(
    key="ecmwf_era5_land",
    agency="ECMWF Copernicus Climate Change Service (via Open-Meteo)",
    country="European Union",
    name="ERA5 and ERA5-Land reanalysis archive",
    description=(
        "Hourly atmospheric reanalysis. GEOFF reaches it through the "
        "Open-Meteo historical archive API, which serves ERA5 and ERA5-Land "
        "with elevation-aware downscaling and needs no credentials."
    ),
    variables=["temperature_2m", "relative_humidity_2m", "precipitation",
               "snowfall", "snow_depth", "surface_pressure", "wind_speed_10m",
               "wind_gusts_10m", "freezing_level_height"],
    units="SI; snowfall in cm, snow depth in m",
    spatial_resolution="ERA5 about 31 km, ERA5-Land about 9 km, downscaled to a point",
    temporal_resolution="hourly",
    temporal_coverage="1940 to about five days before present",
    geographic_coverage="global",
    licence="Copernicus/ECMWF licence; Open-Meteo non-commercial use free",
    access_method="HTTP JSON API, no key required",
    access_restrictions="Fair-use rate limits on the free tier",
    endpoint=gcfg.OPEN_METEO_ARCHIVE,
    documentation="https://open-meteo.com/en/docs/historical-weather-api",
    citation=(
        "Hersbach, H. et al. ERA5 hourly data on single levels. Copernicus "
        "Climate Change Service. Served via Open-Meteo."
    ),
    probe_url=(
        f"{gcfg.OPEN_METEO_ARCHIVE}?latitude=32.24&longitude=77.19"
        "&start_date=2024-01-29&end_date=2024-01-30&daily=snowfall_sum"
    ),
    used_for=(
        "Historical event reconstruction, hindcast validation and the "
        "climatological baseline against which anomalies are measured."
    ),
    integration="retrieval",
    limitations=[
        "A reanalysis is a model constrained by assimilated observations, not "
        "a measurement. Over the Himalaya, where assimilated station data is "
        "sparse, it is weakly constrained.",
        "The native grid cannot resolve a valley 2 to 5 km wide. Open-Meteo's "
        "elevation downscaling helps with temperature but cannot create "
        "orographic precipitation detail that the parent model never had.",
        "ERA5 snowfall over complex terrain carries large and spatially "
        "correlated bias; GEOFF treats it as a reference series to be "
        "validated against, not as truth.",
    ],
))

# -- Forecast ---------------------------------------------------------------
_add(DataSource(
    key="open_meteo_forecast",
    agency="Open-Meteo (ECMWF, DWD, Meteo-France, NOAA GFS inputs)",
    country="International",
    name="Open-Meteo numerical weather prediction API",
    description=(
        "Aggregated NWP forecasts from national weather services, with "
        "elevation-aware downscaling to a requested point elevation. This is "
        "GEOFF's forecast backbone because it is credential-free, exposes the "
        "exact variables snowfall work needs, and lets the caller specify the "
        "elevation to downscale to, which is essential in a valley spanning "
        "4 km of relief."
    ),
    variables=["temperature_2m", "relative_humidity_2m", "precipitation",
               "snowfall", "snow_depth", "surface_pressure",
               "freezing_level_height", "wind_speed_10m", "wind_gusts_10m",
               "cloud_cover", "weather_code"],
    units="SI; snowfall cm/h, precipitation mm/h, freezing level m",
    spatial_resolution="model dependent, about 2 km (ICON-D2) to 25 km (GFS)",
    temporal_resolution="hourly",
    temporal_coverage="up to 92 past days and 16 forecast days",
    geographic_coverage="global",
    licence="Non-commercial use free, attribution requested; CC BY 4.0 data",
    access_method="HTTP JSON API, no key required",
    access_restrictions="Fair-use daily request limit on the free tier",
    endpoint=gcfg.OPEN_METEO_FORECAST,
    documentation="https://open-meteo.com/en/docs",
    citation="Zippenfenig, P. Open-Meteo.com Weather API.",
    probe_url=(
        f"{gcfg.OPEN_METEO_FORECAST}?latitude=32.24&longitude=77.19"
        "&hourly=temperature_2m&forecast_days=1"
    ),
    used_for=(
        "The externally sourced forecast that GEoff downscales by elevation "
        "and repartitions into rain and snow."
    ),
    integration="retrieval",
    limitations=[
        "This is an external forecast product, not a GEOFF prediction. The "
        "interface labels it as such everywhere it appears.",
        "Even a 2 km model smooths the ridges and side valleys that control "
        "local snowfall here, so point forecasts carry orographic error that "
        "GEOFF's downscaling reduces but cannot remove.",
        "The free tier is rate limited, so a dense spatial query must be "
        "sampled and cached rather than issued per grid cell.",
    ],
))

# -- Infrastructure and settlement -----------------------------------------
_add(DataSource(
    key="osm_overpass",
    agency="OpenStreetMap contributors",
    country="International",
    name="OpenStreetMap infrastructure via Overpass API",
    description=(
        "Roads, settlements, health facilities, emergency services, bridges "
        "and power infrastructure for the study area."
    ),
    variables=["highway", "place", "amenity", "bridge", "power", "waterway"],
    spatial_resolution="vector geometry",
    temporal_resolution="continuously edited; snapshot at retrieval",
    temporal_coverage="current snapshot",
    geographic_coverage="global",
    licence="Open Database License (ODbL) 1.0; attribution required",
    access_method="Overpass QL over HTTP; GEOFF tries several mirrors",
    access_restrictions="Public, rate limited; main instance often blocked",
    endpoint=gcfg.OVERPASS_MIRRORS[0],
    citation="OpenStreetMap contributors, https://www.openstreetmap.org/copyright",
    probe_url=gcfg.OVERPASS_MIRRORS[0].replace("/interpreter", "/status"),
    used_for=(
        "The road graph for accessibility, the settlement list for exposure, "
        "and the hospital locations for Time to Essential Services."
    ),
    integration="retrieval",
    limitations=[
        "Volunteer-contributed, so completeness varies. Mountain tracks and "
        "unpaved village links are less complete than the main highway.",
        "A mapped feature is not a verified operational facility. GEOFF marks "
        "every OSM asset operational_status='unverified'.",
        "Road class is a proxy for importance, not a measured capacity, and "
        "no OSM tag records winter maintenance priority, which is what "
        "actually determines whether a road stays open.",
    ],
))

_add(DataSource(
    key="osm_nominatim",
    agency="OpenStreetMap contributors",
    country="International",
    name="Nominatim geocoding",
    description="Place-name search and reverse geocoding over OSM data.",
    variables=["place name", "coordinates", "administrative hierarchy"],
    spatial_resolution="point",
    temporal_resolution="current snapshot",
    temporal_coverage="current",
    geographic_coverage="global",
    licence="ODbL 1.0",
    access_method="HTTP JSON API with a required User-Agent",
    access_restrictions="Maximum one request per second; no bulk use",
    endpoint=gcfg.NOMINATIM,
    citation="OpenStreetMap contributors via Nominatim.",
    probe_url=f"{gcfg.NOMINATIM}?q=Manali&format=json&limit=1",
    used_for="Resolving place names when a user asks GEoff about a settlement.",
    integration="retrieval",
    limitations=["Strict rate limit makes it unsuitable for bulk geocoding."],
))

_add(DataSource(
    key="imd_forecast",
    agency="India Meteorological Department",
    country="India",
    name="IMD forecasts, warnings and station observations",
    description=(
        "India's official meteorological authority, issuing the district "
        "warnings and nowcasts that actually govern response in Himachal "
        "Pradesh."
    ),
    variables=["district warnings", "station observations", "nowcasts"],
    spatial_resolution="district and station",
    temporal_resolution="daily bulletins and nowcasts",
    temporal_coverage="current and archived",
    geographic_coverage="India",
    licence="IMD terms; data supply policy applies to bulk access",
    access_method="Public web bulletins; bulk data via written request to IMD Pune",
    access_restrictions=(
        "No open programmatic API for bulk observations. Bulk historical data "
        "is supplied on request under the IMD data supply policy, sometimes "
        "with a charge."
    ),
    endpoint="https://mausam.imd.gov.in/",
    citation="India Meteorological Department, Ministry of Earth Sciences.",
    used_for=(
        "Documented as the authoritative operational source. GEOFF does not "
        "retrieve it and does not attempt to replicate or supersede it."
    ),
    integration="documented",
    limitations=[
        "Absence of an open API means GEOFF cannot cross-check its estimates "
        "against the official forecast automatically. This is the single most "
        "significant validation gap for an Indian deployment.",
        "GEOFF is not an operational warning authority. For any real decision "
        "the IMD bulletin and the district administration take precedence.",
    ],
))

_add(DataSource(
    key="hp_sdma",
    agency="Himachal Pradesh State Disaster Management Authority",
    country="India",
    name="HP SDMA disaster records and advisories",
    description=(
        "State disaster management authority publishing incident reports, "
        "road closure advisories and hazard documentation for Himachal."
    ),
    variables=["incident reports", "road status advisories", "hazard zonation"],
    spatial_resolution="district and road segment",
    temporal_resolution="event driven",
    temporal_coverage="recent years",
    geographic_coverage="Himachal Pradesh",
    licence="Government of Himachal Pradesh terms",
    access_method="Web publications, PDF; no programmatic API",
    access_restrictions="Manual retrieval only",
    endpoint="https://hpsdma.nic.in/",
    citation="Himachal Pradesh State Disaster Management Authority.",
    used_for=(
        "Documented as the ground-truth source for road closures that GEOFF's "
        "accessibility model would need in order to be validated."
    ),
    integration="documented",
    limitations=[
        "Published as narrative PDF rather than structured data, so observed "
        "road closures cannot be ingested automatically. GEOFF's closure "
        "model is therefore unvalidated against observed closures, which is "
        "its most important outstanding limitation.",
    ],
))

_add(DataSource(
    key="worldpop",
    agency="WorldPop / University of Southampton",
    country="International",
    name="WorldPop gridded population",
    description="Modelled gridded population estimates at 100 m.",
    variables=["population count"],
    units="persons per cell",
    spatial_resolution="100 m",
    temporal_resolution="annual",
    temporal_coverage="2000 to 2020",
    geographic_coverage="global",
    licence="CC BY 4.0",
    access_method="Direct GeoTIFF download per country-year",
    access_restrictions="None, but country rasters are large",
    endpoint="https://hub.worldpop.org/",
    citation="WorldPop, University of Southampton. doi:10.5258/SOTON/WP00645",
    used_for=(
        "Documented as the preferred population surface. GEOFF currently "
        "derives settlement population from OSM place tags where present, "
        "which is sparser but needs no multi-gigabyte national download."
    ),
    integration="documented",
    limitations=[
        "A modelled product, not a census. In mountain terrain its "
        "dasymetric redistribution can place population on implausible slopes.",
        "Does not represent the tourist population, which in Manali can "
        "exceed the resident population in season and is the group most "
        "likely to be stranded by a Rohtang closure.",
    ],
))

_add(DataSource(
    key="noaa_ghcn",
    agency="NOAA National Centers for Environmental Information",
    country="United States (global archive)",
    name="GHCN-Daily ground station observations",
    description=(
        "Daily land-surface observations from the Global Historical "
        "Climatology Network. Three stations sit inside or adjacent to the "
        "Manali study area: MANALI at 2,039 m, KOTHI at 2,438 m and KOKSAR "
        "at 3,204 m, the last north of Rohtang Pass in the Lahaul rain "
        "shadow."
    ),
    variables=["PRCP daily precipitation"],
    units="tenths of a millimetre, converted to mm on read",
    spatial_resolution="point",
    temporal_resolution="daily",
    temporal_coverage="1951 to 1970 for the stations in this valley",
    geographic_coverage="global; three stations in the study area",
    licence="US Government open data, public domain",
    access_method="Direct HTTP download of fixed-width text, no key",
    access_restrictions="None. Files are static and cached permanently.",
    endpoint="https://www.ncei.noaa.gov/pub/data/ghcn/daily/",
    documentation=(
        "https://www.ncei.noaa.gov/products/land-based-station/"
        "global-historical-climatology-network-daily"
    ),
    citation=(
        "Menne, M. J. et al. Global Historical Climatology Network - Daily "
        "(GHCN-Daily). NOAA NCEI."
    ),
    probe_url="https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt",
    probe_method="GET",
    used_for=(
        "Observed winter precipitation climatology, and the observed "
        "elevation gradient across the Rohtang divide."
    ),
    integration="in use",
    limitations=[
        "Records end in 1970, so these stations cannot validate a "
        "present-day forecast. GEOFF previously claimed that no station was "
        "reachable at all; that was wrong and had never been checked. The "
        "real limitation is the record period, not reachability.",
        "Precipitation only. No temperature, so they cannot constrain the "
        "lapse rate, and no phase, so they say nothing directly about snow.",
        "The MANALI station has only seven complete winter months, too few "
        "to anchor the low-elevation end of a gradient. GEOFF excludes it "
        "from the fit and reports the exclusion.",
        "High-altitude gauges under-catch snow in wind, often by tens of "
        "percent, so the Koksar total is more likely understated than "
        "overstated and the real cross-divide contrast may be smaller.",
    ],
))

_add(DataSource(
    key="metno_forecast",
    agency="Norwegian Meteorological Institute (met.no)",
    country="Norway (global product)",
    name="met.no Locationforecast 2.0",
    description=(
        "Point weather forecast from the Norwegian Meteorological "
        "Institute. GEOFF's fallback provider, used when the primary is "
        "unreachable or out of quota."
    ),
    variables=["air_temperature", "relative_humidity", "precipitation_amount",
               "air_pressure_at_sea_level", "wind_speed",
               "wind_from_direction", "cloud_area_fraction"],
    units="degC, %, mm, hPa, m/s, degrees, %",
    spatial_resolution="model dependent",
    temporal_resolution="hourly to about 60 hours, then 6-hourly",
    temporal_coverage="about 9 days ahead",
    geographic_coverage="global",
    licence="NLOD / CC BY 4.0, attribution required",
    access_method="HTTP JSON API, no key, descriptive User-Agent required",
    access_restrictions=(
        "No published hard limit; met.no asks for a descriptive User-Agent "
        "and reasonable use. GEOFF budgets its own requests."
    ),
    endpoint="https://api.met.no/weatherapi/locationforecast/2.0/compact",
    documentation=(
        "https://api.met.no/weatherapi/locationforecast/2.0/documentation"
    ),
    citation="Norwegian Meteorological Institute, Locationforecast 2.0.",
    probe_url=(
        "https://api.met.no/weatherapi/locationforecast/2.0/compact"
        "?lat=32.24&lon=77.19&altitude=2050"
    ),
    probe_method="GET",
    used_for=(
        "Fallback forecast, so one provider's quota cannot take GEOFF down."
    ),
    integration="in use",
    limitations=[
        "No freezing-level height, snow depth or provider snowfall field, "
        "so GEOFF's comparison against a provider's own snowfall estimate "
        "is unavailable while this source is in use.",
        "No wind gust field, so strong wind, gale and blizzard hazards are "
        "reported as unassessable rather than as absent.",
        "Beyond about 60 hours the series steps to 6-hourly and GEOFF "
        "spreads each total evenly across its hours, smoothing real peaks.",
    ],
))



# ---------------------------------------------------------------------------
# Probing
# ---------------------------------------------------------------------------
_PROBE_CACHE = gcfg.GEOFF_CACHE / "source_probes.json"


def probe_source(src: DataSource, timeout: float | None = None) -> DataSource:
    """Issue the source's probe request and record what actually happened.

    This is what lets the Data Observatory show a tested status. A source
    without a probe stays ``unknown``: GEOFF does not infer availability.
    """
    if not src.probe_url:
        src.status = "manual_only" if src.integration == "documented" else "unknown"
        src.status_detail = (
            "No programmatic endpoint to test. Access is through a portal or a "
            "credentialed workflow, so GEOFF documents this source rather than "
            "claiming a connection."
        )
        src.last_probe_utc = _now()
        return src

    timeout = timeout or gcfg.HTTP_TIMEOUT_S
    t0 = time.perf_counter()
    try:
        data = None
        headers = {"User-Agent": gcfg.USER_AGENT, "Accept": "*/*"}
        if src.probe_method == "POST" and src.probe_body is not None:
            data = json.dumps(src.probe_body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            src.probe_url, data=data, headers=headers, method=src.probe_method
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            src.http_code = resp.status
            resp.read(2048)
        src.latency_ms = (time.perf_counter() - t0) * 1000.0
        src.status = "available"
        src.status_detail = f"HTTP {src.http_code} in {src.latency_ms:.0f} ms."
    except urllib.error.HTTPError as exc:
        src.latency_ms = (time.perf_counter() - t0) * 1000.0
        src.http_code = exc.code
        if exc.code in (401, 403):
            src.status = "auth_required"
            src.status_detail = (
                f"HTTP {exc.code}. The endpoint is reachable and answered, but "
                "refused without credentials. This confirms the service exists; "
                "GEOFF simply has no account configured."
            )
        elif exc.code == 429:
            src.status = "rate_limited"
            src.status_detail = f"HTTP 429: rate limited. Retry later."
        else:
            src.status = "error"
            src.status_detail = f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        src.latency_ms = (time.perf_counter() - t0) * 1000.0
        src.status = "unreachable"
        src.status_detail = (
            f"No response ({type(exc).__name__}: {str(exc)[:120]}). This may be "
            "the service, the network or a firewall; GEOFF cannot tell which."
        )
    src.last_probe_utc = _now()
    log.info("probe %-22s -> %-14s %s", src.key, src.status, src.status_detail[:60])
    return src


def _now() -> str:
    import datetime as _dt

    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def probe_all(
    keys: list[str] | None = None, timeout: float = 20.0, save: bool = True
) -> dict[str, DataSource]:
    """Probe every catalogued source and optionally persist the results."""
    out: dict[str, DataSource] = {}
    for key, src in SOURCE_CATALOGUE.items():
        if keys and key not in keys:
            continue
        out[key] = probe_source(src, timeout=timeout)
    if save:
        try:
            _PROBE_CACHE.parent.mkdir(parents=True, exist_ok=True)
            _PROBE_CACHE.write_text(
                json.dumps(
                    {
                        k: {
                            "status": v.status, "status_detail": v.status_detail,
                            "http_code": v.http_code, "latency_ms": v.latency_ms,
                            "last_probe_utc": v.last_probe_utc,
                        }
                        for k, v in out.items()
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as exc:
            log.warning("could not persist probe results: %s", exc)
    return out


def cached_probe_results() -> dict[str, dict[str, Any]]:
    """Load persisted probe results, applying them to the catalogue."""
    if not _PROBE_CACHE.exists():
        return {}
    try:
        payload = json.loads(_PROBE_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    for key, rec in payload.items():
        src = SOURCE_CATALOGUE.get(key)
        if src:
            src.status = rec.get("status", "unknown")
            src.status_detail = rec.get("status_detail", "")
            src.http_code = rec.get("http_code")
            src.latency_ms = rec.get("latency_ms")
            src.last_probe_utc = rec.get("last_probe_utc")
    return payload


def catalogue_rows() -> list[dict[str, Any]]:
    return [s.to_row() for s in SOURCE_CATALOGUE.values()]


def by_agency() -> dict[str, list[DataSource]]:
    out: dict[str, list[DataSource]] = {}
    for s in SOURCE_CATALOGUE.values():
        out.setdefault(s.agency.split(" (")[0], []).append(s)
    return out


def summary() -> dict[str, Any]:
    n = len(SOURCE_CATALOGUE)
    counts: dict[str, int] = {}
    for s in SOURCE_CATALOGUE.values():
        counts[s.status] = counts.get(s.status, 0) + 1
    integ: dict[str, int] = {}
    for s in SOURCE_CATALOGUE.values():
        integ[s.integration] = integ.get(s.integration, 0) + 1
    return {
        "n_sources": n,
        "n_agencies": len({s.agency.split(" (")[0] for s in SOURCE_CATALOGUE.values()}),
        "n_countries": len({s.country for s in SOURCE_CATALOGUE.values()}),
        "by_status": counts,
        "by_integration": integ,
        "n_indian_sources": sum(1 for s in SOURCE_CATALOGUE.values() if s.country == "India"),
        "total_limitations": sum(len(s.limitations) for s in SOURCE_CATALOGUE.values()),
    }
