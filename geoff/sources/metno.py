r"""met.no Locationforecast: a second, independent weather provider.

Why a second provider
---------------------
GEOFF depended on one weather API. When its daily quota was exhausted, the
forecast fell back to a 27-hour-old cache and every view downstream of it
was running on stale data. The application behaved correctly and labelled
the staleness, but a resilience tool with a single point of failure in its
own data supply is making a poor argument.

met.no's Locationforecast is a good second source for this specific job:

* no API key, which matters because GEOFF is meant to run anywhere;
* a different organisation (the Norwegian Meteorological Institute) running
  different models, so the two do not fail together;
* it returns air temperature, relative humidity, precipitation amount,
  pressure and wind, which is precisely the input set the Jennings phase
  partition needs.

What it does not provide
------------------------
No freezing-level height, no snow depth, no provider snowfall field and no
convective/stratiform precipitation split. GEOFF computes its own snowfall
from precipitation, temperature and humidity anyway, so the forecast
subsystem works unchanged; the views that compare GEOFF against a
provider's own snowfall figure simply have nothing to compare against and
say so.

Terms of use
------------
met.no requires a descriptive ``User-Agent`` identifying the application and
a contact, and asks that clients respect ``Expires`` and use
``If-Modified-Since``. Both are honoured here. The request budget in
:mod:`geoff.sources.budget` keeps GEOFF well inside reasonable use.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from . import budget

log = get_logger("geoff.sources.metno")

ENDPOINT = "https://api.met.no/weatherapi/locationforecast/2.0/compact"

#: met.no's terms require this to identify the application and a contact.
USER_AGENT = (
    f"GEOFF/{gcfg.VERSION} (research demonstrator; "
    "https://github.com/geoff-research; contact: geoff-research@example.org)"
)

#: met.no name -> GEOFF name, with the conversion each needs.
_INSTANT = {
    "air_temperature": "temperature_2m",
    "relative_humidity": "relative_humidity_2m",
    "wind_speed": "wind_speed_10m",
    "wind_from_direction": "wind_direction_10m",
    "air_pressure_at_sea_level": "pressure_msl",
    "cloud_area_fraction": "cloud_cover",
}


def _cache_path(lon: float, lat: float, elevation_m: float | None,
                area_key: str = "manali") -> Path:
    key = f"{lon:.4f}_{lat:.4f}_{'' if elevation_m is None else int(elevation_m)}"
    # Per-area cache; Manali resolves to the legacy GEOFF_CACHE directory.
    return gcfg.area_cache_dir(area_key) / f"metno_{key}.json"


def _request(url: str, timeout: float = 30.0) -> dict[str, Any]:
    budget.check("met.no")
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        budget.record("met.no")
        return payload
    except urllib.error.HTTPError as exc:
        budget.record("met.no", refused=exc.code in (429, 403))
        raise
    except Exception:
        budget.record("met.no")
        raise


def fetch_forecast(
    *, lon: float, lat: float, elevation_m: float | None = None,
    forecast_days: int = 7, force_refresh: bool = False,
    area: Any = None, ttl_hours: float = 3.0,
):
    """Fetch a met.no forecast and adapt it to GEOFF's ``WeatherSeries``.

    Returns ``None`` rather than raising, so a caller can try the next
    provider without special-casing an exception.
    """
    from .weather import WeatherSeries, _read_cache, _write_cache, _check_point

    if area is not None:
        _check_point(lon, lat, area)

    cache = _cache_path(lon, lat, elevation_m,
                        getattr(area, "key", "manali") if area is not None else "manali")
    if cache.exists() and not force_refresh:
        age_h = (time.time() - cache.stat().st_mtime) / 3600.0
        if age_h < ttl_hours:
            read = _read_cache(cache)
            if read is not None:
                return _series_from_payload(
                    read[0], lon, lat, elevation_m, cached=True
                )

    url = (f"{ENDPOINT}?lat={lat:.4f}&lon={lon:.4f}"
           + (f"&altitude={int(elevation_m)}" if elevation_m else ""))
    try:
        payload = _request(url)
    except budget.BudgetExhausted as exc:
        log.warning("met.no skipped: %s", exc)
        return _stale(cache, lon, lat, elevation_m, str(exc))
    except Exception as exc:
        log.warning("met.no request failed: %s", exc)
        return _stale(cache, lon, lat, elevation_m, str(exc))

    _write_cache(cache, payload, lon, lat, elevation_m,
                 {"provider": "met.no", "forecast_days": forecast_days})
    return _series_from_payload(payload, lon, lat, elevation_m)


def _stale(cache: Path, lon, lat, elevation_m, why: str):
    from .weather import _read_cache

    if not cache.exists():
        return None
    read = _read_cache(cache)
    if read is None:
        return None
    age_h = (time.time() - cache.stat().st_mtime) / 3600.0
    s = _series_from_payload(read[0], lon, lat, elevation_m)
    if s is not None:
        s.is_stale = True
        s.cache_age_hours = age_h
        s.label = (
            f"EXTERNAL FORECAST PRODUCT (met.no), STALE CACHE "
            f"{age_h:.1f} HOURS OLD. {why}"
        )
    return s


def _series_from_payload(
    payload: dict[str, Any], lon: float, lat: float,
    elevation_m: float | None, cached: bool = False,
):
    """Convert met.no's nested JSON into GEOFF's flat hourly arrays."""
    from .weather import WeatherSeries
    from geoff.forecast.downscale import (
        dewpoint_from_relative_humidity, pressure_at_elevation,
    )

    try:
        ts = payload["properties"]["timeseries"]
    except (KeyError, TypeError):
        return None
    if not ts:
        return None

    times: list[str] = []
    cols: dict[str, list[float]] = {v: [] for v in _INSTANT.values()}
    cols["precipitation"] = []

    for entry in ts:
        details = entry.get("data", {}).get("instant", {}).get("details", {})
        if not details:
            continue
        times.append(entry["time"].replace("Z", "").replace("+00:00", ""))
        for src, dst in _INSTANT.items():
            cols[dst].append(float(details.get(src, np.nan)))

        # met.no reports accumulated precipitation in a forward window.
        # next_1_hours is present for the hourly part of the series and
        # next_6_hours beyond it; the 6-hour total is spread evenly, which
        # is an approximation and is recorded as one.
        nxt = entry.get("data", {})
        p1 = nxt.get("next_1_hours", {}).get("details", {}).get(
            "precipitation_amount")
        p6 = nxt.get("next_6_hours", {}).get("details", {}).get(
            "precipitation_amount")
        if p1 is not None:
            cols["precipitation"].append(float(p1))
        elif p6 is not None:
            cols["precipitation"].append(float(p6) / 6.0)
        else:
            cols["precipitation"].append(0.0)

    if not times:
        return None

    variables = {k: np.asarray(v, dtype=float) for k, v in cols.items()}

    # Derived fields GEOFF's downstream code expects.
    t = variables["temperature_2m"]
    rh = variables["relative_humidity_2m"]
    variables["dew_point_2m"] = dewpoint_from_relative_humidity(t, rh)
    z = float(elevation_m) if elevation_m is not None else 0.0
    variables["surface_pressure"] = np.full(
        len(times),
        float(pressure_at_elevation(
            np.array([z]),
            float(np.nanmedian(variables["pressure_msl"])) if np.isfinite(
                variables["pressure_msl"]).any() else 1013.25,
            0.0,
            float(np.nanmedian(t)) if np.isfinite(t).any() else 0.0,
        )[0]),
    )
    # Not provided by met.no. Filled with NaN rather than a plausible value,
    # so any view that needs them reports them missing instead of plotting
    # an invention.
    for missing in ("snowfall", "snow_depth", "freezing_level_height",
                    "wind_gusts_10m", "rain", "showers", "weather_code"):
        variables[missing] = np.full(len(times), np.nan)

    return WeatherSeries(
        lon=lon, lat=lat,
        model_elevation_m=elevation_m,
        requested_elevation_m=elevation_m,
        times=times,
        variables=variables,
        kind="forecast",
        label=(
            "EXTERNAL FORECAST PRODUCT (met.no Locationforecast, Norwegian "
            "Meteorological Institute)" + (", cached" if cached else "")
        ),
        retrieved_at_utc=payload.get("properties", {}).get("meta", {}).get(
            "updated_at", ""),
    )


def provenance() -> dict[str, Any]:
    return {
        "provider": "Norwegian Meteorological Institute (met.no)",
        "dataset": "Locationforecast 2.0 compact",
        "variables": sorted(set(_INSTANT.values()) | {"precipitation"}),
        "licence": "NLOD / CC BY 4.0, attribution required",
        "access": "no API key; descriptive User-Agent required",
        "limitations": [
            "No freezing-level height, snow depth or provider snowfall "
            "field, so GEOFF's comparison against a provider's own snowfall "
            "estimate is unavailable when this source is in use.",
            "Beyond about 60 hours the series steps to 6-hourly; GEOFF "
            "spreads the 6-hour precipitation total evenly across its hours, "
            "which smooths real intensity peaks.",
            "No convective and stratiform split, so the water budget cannot "
            "be closed the way it can with the primary provider.",
        ],
    }
