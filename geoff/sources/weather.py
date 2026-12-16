"""Meteorological acquisition: forecasts and the reanalysis archive.

GEOFF uses Open-Meteo as its meteorological backbone for three reasons that
matter scientifically rather than merely conveniently. It serves the exact
variables precipitation-phase work needs, including relative humidity and
surface pressure, which most free APIs omit. It accepts an explicit
``elevation`` and downscales to it, which is indispensable in a valley
spanning four kilometres of relief. And it exposes the same variable set for
both forecast and the ERA5 archive, so a hindcast and a forecast can be run
through identical code.

A hard rule applies throughout: what comes back from this module is an
**external forecast product** or a **reanalysis**, never a GEOFF prediction.
Everything is labelled accordingly and the distinction survives into the user
interface.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance

from . import budget

log = get_logger("geoff.sources.weather")

#: Default study-area guard for the point fetchers. Passing ``area=None``
#: disables the containment check for a deliberate out-of-area lookup.
_STUDY_DEFAULT = gcfg.STUDY_AREAS["manali"]

#: Hourly variables GEOFF requests. Humidity and pressure are included
#: specifically so the Jennings precipitation-phase model can be applied;
#: a temperature-only request would force the naive threshold the directive
#: warns against.
HOURLY_VARS = (
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "rain",
    # `showers` is requested because Open-Meteo's `precipitation` is
    # rain + showers + snow water equivalent. Without showers, subtracting
    # rain alone from precipitation attributes convective rainfall to snow
    # and produces an impossible snow-to-liquid ratio.
    "showers",
    "snowfall",
    "snow_depth",
    "surface_pressure",
    "pressure_msl",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "freezing_level_height",
    "weather_code",
)

ARCHIVE_HOURLY_VARS = (
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "rain",
    "snowfall",
    "snow_depth",
    "surface_pressure",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
)

UNITS = {
    "temperature_2m": "degC", "relative_humidity_2m": "percent",
    "dew_point_2m": "degC", "precipitation": "mm", "rain": "mm",
    "snowfall": "cm", "snow_depth": "m", "surface_pressure": "hPa",
    "pressure_msl": "hPa", "cloud_cover": "percent",
    "wind_speed_10m": "m/s", "wind_gusts_10m": "m/s",
    "wind_direction_10m": "degrees", "freezing_level_height": "m",
    "weather_code": "WMO code",
}


class QuotaExhausted(RuntimeError):
    """The provider refused because its DAILY quota is gone.

    Distinct from a per-minute rate limit: waiting a few seconds will not
    help, and the correct response is to use another provider or cached
    data until the quota resets.
    """


class RateLimited(RuntimeError):
    """Raised when the provider reports a rate limit, so callers can back off."""


@dataclass
class WeatherSeries:
    """An hourly series at one point, from forecast or reanalysis."""

    lon: float
    lat: float
    requested_elevation_m: float | None
    model_elevation_m: float | None
    times: list[str] = field(default_factory=list)
    variables: dict[str, np.ndarray] = field(default_factory=dict)
    kind: str = "forecast"                  # forecast | reanalysis
    source: str = "Open-Meteo"
    model: str = ""
    retrieved_at_utc: str = ""
    label: str = ""                         # how the UI must describe this
    is_stale: bool = False                  # served from an expired cache
    cache_age_hours: float | None = None    # age when stale

    @property
    def n_hours(self) -> int:
        return len(self.times)

    def var(self, name: str) -> np.ndarray:
        return self.variables.get(name, np.full(self.n_hours, np.nan))

    def daily_sum(self, name: str) -> np.ndarray:
        v = self.var(name)
        n = (len(v) // 24) * 24
        return v[:n].reshape(-1, 24).sum(axis=1) if n else np.zeros(0)

    def daily_mean(self, name: str) -> np.ndarray:
        v = self.var(name)
        n = (len(v) // 24) * 24
        return v[:n].reshape(-1, 24).mean(axis=1) if n else np.zeros(0)

    def daily_min(self, name: str) -> np.ndarray:
        v = self.var(name)
        n = (len(v) // 24) * 24
        return v[:n].reshape(-1, 24).min(axis=1) if n else np.zeros(0)

    def daily_max(self, name: str) -> np.ndarray:
        v = self.var(name)
        n = (len(v) // 24) * 24
        return v[:n].reshape(-1, 24).max(axis=1) if n else np.zeros(0)

    @property
    def dates(self) -> list[str]:
        return sorted({t[:10] for t in self.times})

    def summary(self) -> dict[str, Any]:
        return {
            "point": [round(self.lon, 4), round(self.lat, 4)],
            "requested_elevation_m": self.requested_elevation_m,
            "model_elevation_m": self.model_elevation_m,
            "n_hours": self.n_hours,
            "kind": self.kind,
            "label": self.label,
            "variables": sorted(self.variables),
            "period": f"{self.times[0]} to {self.times[-1]}" if self.times else "",
        }


def _request_unbudgeted(url: str, params: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
    timeout = timeout or gcfg.HTTP_TIMEOUT_S
    qs = urllib.parse.urlencode(params, doseq=True)
    full = f"{url}?{qs}"
    last: Exception | None = None
    for attempt in range(gcfg.HTTP_RETRIES + 1):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": gcfg.USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict) and payload.get("error"):
                reason = str(payload.get("reason", "unknown"))
                low = reason.lower()
                # A daily quota and a per-minute rate limit arrive through
                # the same field and need opposite responses: one clears in
                # seconds, the other not until midnight UTC. Treating them
                # alike made GEOFF retry a quota refusal, which spent more
                # of a quota that was already gone.
                if "daily" in low or "tomorrow" in low:
                    raise QuotaExhausted(reason)
                if "limit" in low:
                    raise RateLimited(reason)
                raise RuntimeError(reason)
            return payload
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise RateLimited(f"HTTP 429 from {url}") from exc
            last = exc
        except (RateLimited, QuotaExhausted):
            raise
        except Exception as exc:
            last = exc
        if attempt < gcfg.HTTP_RETRIES:
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"request failed: {last}")

def _request(url: str, params: dict[str, Any], timeout: float = 45.0) -> dict[str, Any]:
    """Issue a request, after checking GEOFF's own budget for this provider.

    The budget is checked *before* the call, not inferred from a 429
    afterwards. Discovering a limit by hitting it is how GEOFF exhausted a
    whole day's quota: by the time the provider says no, the requests are
    already spent.
    """
    budget.check("open-meteo")
    try:
        payload = _request_unbudgeted(url, params, timeout)
        budget.record("open-meteo")
        return payload
    except (RateLimited, QuotaExhausted):
        budget.record("open-meteo", refused=True)
        raise
    except Exception:
        budget.record("open-meteo")
        raise



def _cache_key(prefix: str, area_key: str = "manali", **kw: Any) -> Path:
    import hashlib

    # The hash covers the request parameters only, so Manali cache filenames
    # are unchanged from before the area split; the directory is per area
    # (Manali keeps using the legacy GEOFF_CACHE location).
    h = hashlib.sha256(json.dumps(kw, sort_keys=True).encode()).hexdigest()[:16]
    return gcfg.area_cache_dir(area_key) / f"{prefix}_{h}.json"


def _series_from_payload(
    payload: dict[str, Any], lon: float, lat: float,
    requested_elevation: float | None, kind: str, label: str, model: str = "",
) -> WeatherSeries:
    import datetime as _dt

    hourly = payload.get("hourly", {}) or {}
    times = list(hourly.get("time", []))
    variables: dict[str, np.ndarray] = {}
    for k, v in hourly.items():
        if k == "time":
            continue
        arr = np.array([np.nan if x is None else float(x) for x in v], dtype=float)
        variables[k] = arr
    # Open-Meteo returns wind in km/h by default; GEOFF works in m/s.
    for wind_key in ("wind_speed_10m", "wind_gusts_10m"):
        if wind_key in variables and payload.get("hourly_units", {}).get(wind_key) == "km/h":
            variables[wind_key] = variables[wind_key] / 3.6
    return WeatherSeries(
        lon=float(payload.get("longitude", lon)),
        lat=float(payload.get("latitude", lat)),
        requested_elevation_m=requested_elevation,
        model_elevation_m=payload.get("elevation"),
        times=times, variables=variables, kind=kind,
        model=model or ",".join(payload.get("model", []) or []),
        retrieved_at_utc=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        label=label,
    )


def _write_cache(
    cache: Path, payload: dict[str, Any], lon: float, lat: float,
    elevation_m: float | None, params: dict[str, Any] | None = None,
) -> None:
    """Persist a payload together with the request that produced it.

    The requested coordinates are stored because the provider returns the
    coordinates of its own grid cell, which in this valley sits up to about
    9 km from the point asked for. Matching a cache entry on the returned
    coordinates therefore fails for the very request that created it, which
    is how a working rate-limit fallback came to look broken.
    """
    try:
        cache.write_text(json.dumps({
            "_geoff_request": {
                "lon": float(lon), "lat": float(lat),
                "elevation_m": None if elevation_m is None else float(elevation_m),
                "params": dict(params or {}),
            },
            "payload": payload,
        }), encoding="utf-8")
    except Exception:
        pass


def _read_cache(cache: Path) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
    """Read a cache file, accepting both the wrapped and bare layouts."""
    try:
        raw = json.loads(cache.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(raw, dict) and "_geoff_request" in raw and "payload" in raw:
        return raw["payload"], raw["_geoff_request"]
    # older entries stored the provider payload alone
    return raw, None


def _check_point(lon: float, lat: float, area=None) -> None:
    """Refuse coordinates that cannot be what the caller meant.

    This exists because of a real failure. ``(lon, lat)`` and ``(lat, lon)``
    are both plausible-looking argument orders, and Manali's coordinates,
    (77.19, 32.24), are *both* valid when swapped: latitude 77.15 is in the
    Arctic Ocean north of Svalbard, longitude 32.25 is over Russia. Passed the
    wrong way round, a weather API answers happily, and GEOFF would have
    reported a mean December temperature of -14 degC and a 90 m freezing level
    as a Manali forecast. Nothing in the numbers themselves looks broken.

    Two defences are in place. The public fetchers take ``lon`` and ``lat`` as
    keyword-only arguments, so they cannot be swapped positionally. And this
    function refuses a point outside the study area, because asking Manali's
    digital twin for weather a continent away is always a mistake rather than
    a choice.
    """
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"latitude {lat} is out of range; did you swap lon and lat?")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"longitude {lon} is out of range; did you swap lon and lat?")
    if area is None:
        return
    w, sth, e, n = area.bbox
    pad = 1.0        # a degree of slack, so the guard never blocks legitimate
                     # context just outside the study boundary
    if not (w - pad <= lon <= e + pad and sth - pad <= lat <= n + pad):
        raise ValueError(
            f"point ({lon:.4f}, {lat:.4f}) lies outside the {area.name} study "
            f"area {area.bbox} by more than {pad} degree. If this is "
            f"deliberate, pass area=None; if not, check the argument order, "
            f"because longitude and latitude swapped is the usual cause."
        )


def _nearest_cache(
    cache: Path, lon: float, lat: float, elevation_m: float | None,
    must_match: dict[str, Any] | None = None,
) -> "Path | None":
    """Find the newest cache entry for the same place, when the exact request
    has no entry of its own.

    Cache keys include every request parameter, so asking for 7 forecast days
    instead of 8 misses an otherwise perfectly usable entry for the same point
    and elevation. When the provider is unavailable, relaxing those
    parameters is the difference between a degraded view and an empty one.

    ``must_match`` names the parameters that may NOT be relaxed. This exists
    because relaxing all of them was a serious bug: a request for the
    February 2024 storm was served a cached December 2023 window, and GEOFF
    reported one event's weather under another event's name, with nothing in
    the output to show it. For archive requests the start and end dates are
    therefore required to match exactly. Relaxation is only ever safe for
    parameters that do not change what the data is *about*.
    """
    prefix = cache.name.split("_")[0]
    best: Path | None = None
    best_mtime = -1.0
    # Search the same area's cache directory as the exact request, so a
    # stale fallback can never serve another study area's weather.
    for candidate in cache.parent.glob(f"{prefix}_*.json"):
        read = _read_cache(candidate)
        if read is None:
            continue
        payload, request = read
        if request is not None:
            # exact: compare the coordinates actually asked for
            tol_deg, tol_elev = 0.005, 50.0
            cand_lon, cand_lat = request.get("lon"), request.get("lat")
            cand_elev = request.get("elevation_m")
        else:
            # legacy entry: only the provider's snapped grid point is known,
            # so allow a grid cell of slack
            tol_deg, tol_elev = 0.12, 50.0
            cand_lon, cand_lat = payload.get("longitude"), payload.get("latitude")
            cand_elev = payload.get("elevation")
        try:
            if abs(float(cand_lat) - lat) > tol_deg:
                continue
            if abs(float(cand_lon) - lon) > tol_deg:
                continue
        except (TypeError, ValueError):
            continue
        if must_match:
            stored = (request or {}).get("params", {})
            if not stored:
                # A legacy entry carries no stored parameters, so it cannot
                # be shown to describe the right window. Refuse it rather
                # than risk serving the wrong period.
                continue
            if any(stored.get(k) != v for k, v in must_match.items()):
                continue
        if elevation_m is not None:
            if cand_elev is None or abs(float(cand_elev) - float(elevation_m)) > tol_elev:
                continue
        mtime = candidate.stat().st_mtime
        if mtime > best_mtime:
            best, best_mtime = candidate, mtime
    return best


def _serve_stale(
    cache: Path, lon: float, lat: float, elevation_m: float | None,
    kind: str, base_label: str, must_match: dict[str, Any] | None = None,
) -> "WeatherSeries | None":
    """Return an expired cache entry, labelled with its age.

    Serving stale data silently would be the worst outcome: a user would read
    a week-old forecast as current. Serving nothing at all is nearly as bad,
    because a rate limit would empty every view. GEOFF serves the old data
    with its age attached, so the label and the Data Observatory both say so.
    """
    source = cache if cache.exists() else _nearest_cache(
        cache, lon, lat, elevation_m, must_match
    )
    if source is None:
        return None
    read = _read_cache(source)
    if read is None:
        return None
    payload = read[0]
    age_h = (time.time() - source.stat().st_mtime) / 3600.0
    series = _series_from_payload(
        payload, lon, lat, elevation_m, kind,
        f"{base_label}, STALE CACHE {age_h:.1f} HOURS OLD "
        f"(the provider was unavailable, so this is not current)",
    )
    series.is_stale = True
    series.cache_age_hours = age_h
    return series


def fetch_forecast(
    *, lon: float, lat: float,
    elevation_m: float | None = None,
    forecast_days: int = gcfg.FORECAST_DAYS_DEFAULT,
    past_days: int = 2,
    models: str | None = None,
    force_refresh: bool = False,
    area: Any = _STUDY_DEFAULT,
) -> WeatherSeries | None:
    """Fetch an hourly NWP forecast, downscaled to ``elevation_m``.

    Supplying the elevation is what makes this usable in mountain terrain:
    without it the provider uses its own 90 m DEM value for the grid point,
    which in a steep valley can differ from the place of interest by several
    hundred metres and therefore by several degrees.
    """
    _check_point(lon, lat, area)
    params: dict[str, Any] = {
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "hourly": ",".join(HOURLY_VARS),
        "forecast_days": int(min(forecast_days, gcfg.FORECAST_DAYS_MAX)),
        "past_days": int(max(0, min(past_days, 92))),
        "timezone": "UTC",
        "wind_speed_unit": "ms",
    }
    if elevation_m is not None:
        params["elevation"] = round(float(elevation_m))
    if models:
        params["models"] = models

    cache = _cache_key("forecast", getattr(area, "key", "manali"), **params)
    # forecasts go stale, so a cache entry is only reused for three hours
    if cache.exists() and not force_refresh:
        age = time.time() - cache.stat().st_mtime
        if age < 3 * 3600:
            read = _read_cache(cache)
            if read is not None:
                return _series_from_payload(
                    read[0], lon, lat, elevation_m, "forecast",
                    "EXTERNAL FORECAST PRODUCT (cached)",
                )

    try:
        payload = _request(gcfg.OPEN_METEO_FORECAST, params)
    except (RateLimited, QuotaExhausted) as exc:
        # A rate limit must not take the application down, and it must not be
        # hidden either. If a stale cache entry exists, serve it with its age
        # stated in the label so every view downstream shows the data is old.
        stale = _serve_stale(cache, lon, lat, elevation_m, "forecast",
                             "EXTERNAL FORECAST PRODUCT")
        if stale is not None:
            log.warning(
                "forecast rate limited (%s); serving a cache entry %.1f hours old",
                exc, stale.cache_age_hours or 0.0,
            )
            return stale
        log.warning("forecast rate limited and no valid cache: %s", exc)
        return None
    except Exception as exc:
        log.error("forecast request failed: %s", exc)
        stale = _serve_stale(cache, lon, lat, elevation_m, "forecast",
                             "EXTERNAL FORECAST PRODUCT")
        if stale is not None:
            return stale
        return None

    _write_cache(cache, payload, lon, lat, elevation_m, params)

    series = _series_from_payload(
        payload, lon, lat, elevation_m, "forecast",
        "EXTERNAL FORECAST PRODUCT (Open-Meteo, national NWP models)",
    )
    log.info(
        "forecast at (%.3f, %.3f) elev %s: %d hours, model elevation %s m",
        lon, lat, elevation_m, series.n_hours, series.model_elevation_m,
    )
    return series


def fetch_archive(
    *, lon: float, lat: float, start: str, end: str,
    elevation_m: float | None = None,
    force_refresh: bool = False,
    area: Any = _STUDY_DEFAULT,
) -> WeatherSeries | None:
    """Fetch hourly ERA5/ERA5-Land reanalysis for a past window."""
    _check_point(lon, lat, area)
    params: dict[str, Any] = {
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "start_date": start, "end_date": end,
        "hourly": ",".join(ARCHIVE_HOURLY_VARS),
        "timezone": "UTC",
        "wind_speed_unit": "ms",
    }
    if elevation_m is not None:
        params["elevation"] = round(float(elevation_m))

    cache = _cache_key("archive", getattr(area, "key", "manali"), **params)
    if cache.exists() and not force_refresh:
        read = _read_cache(cache)
        if read is not None:
            return _series_from_payload(
                read[0], lon, lat, elevation_m, "reanalysis",
                "REANALYSIS (ERA5 via Open-Meteo, cached)",
            )

    try:
        payload = _request(gcfg.OPEN_METEO_ARCHIVE, params, timeout=90)
    except (RateLimited, QuotaExhausted) as exc:
        stale = _serve_stale(
            cache, lon, lat, elevation_m, "reanalysis",
            "REANALYSIS (ERA5 via Open-Meteo)",
            must_match={"start_date": params["start_date"],
                        "end_date": params["end_date"]},
        )
        if stale is not None:
            log.warning("archive rate limited (%s); serving stale cache", exc)
            return stale
        # Returning None rather than raising: a rate limit is a transient
        # condition of the provider, not a programming error, and every
        # caller here is a view that must still render. The important part
        # is that it returns nothing rather than the wrong window, which is
        # what it used to do.
        log.warning("archive rate limited and no valid cache: %s", exc)
        return None
    except Exception as exc:
        log.error("archive request failed: %s", exc)
        stale = _serve_stale(
            cache, lon, lat, elevation_m, "reanalysis",
            "REANALYSIS (ERA5 via Open-Meteo)",
            must_match={"start_date": params["start_date"],
                        "end_date": params["end_date"]},
        )
        if stale is not None:
            return stale
        return None

    _write_cache(cache, payload, lon, lat, elevation_m, params)

    series = _series_from_payload(
        payload, lon, lat, elevation_m, "reanalysis",
        "REANALYSIS (ERA5 via Open-Meteo), a model product, not a measurement",
    )
    log.info(
        "archive at (%.3f, %.3f) %s..%s: %d hours", lon, lat, start, end, series.n_hours
    )
    return series


def fetch_multi_point(
    points: Sequence[tuple[float, float, float]],
    kind: str = "forecast",
    start: str | None = None,
    end: str | None = None,
    forecast_days: int = gcfg.FORECAST_DAYS_DEFAULT,
    pause_s: float = 0.4,
    area: Any = _STUDY_DEFAULT,
) -> dict[tuple[float, float], WeatherSeries]:
    """Fetch a series per (lon, lat, elevation) point, pacing the requests.

    Points are sampled rather than requested per grid cell: the free tier is
    rate limited, and a 500 m grid over this study area is tens of thousands
    of cells. The sampling scheme and its consequences are recorded by the
    caller in provenance.
    """
    out: dict[tuple[float, float], WeatherSeries] = {}
    for i, (lon, lat, elev) in enumerate(points):
        try:
            if kind == "forecast":
                s = fetch_forecast(lon=lon, lat=lat, elevation_m=elev,
                                   forecast_days=forecast_days, area=area)
            else:
                if not (start and end):
                    raise ValueError("archive requests need start and end")
                s = fetch_archive(lon=lon, lat=lat, start=start, end=end,
                                  elevation_m=elev, area=area)
        except RateLimited:
            log.warning(
                "rate limited after %d of %d points; returning what was fetched",
                i, len(points),
            )
            break
        if s is not None:
            out[(round(lon, 4), round(lat, 4))] = s
        if pause_s and i < len(points) - 1:
            time.sleep(pause_s)
    return out


def weather_provenance(
    series: WeatherSeries, n_points: int = 1, sampling_note: str = ""
) -> DatasetProvenance:
    is_forecast = series.kind == "forecast"
    rec = DatasetProvenance(
        dataset_id=f"geoff__weather_{series.kind}",
        provider=(
            "Open-Meteo aggregating national NWP models (ECMWF, DWD, "
            "Meteo-France, NOAA GFS)" if is_forecast
            else "ECMWF ERA5 / ERA5-Land via Open-Meteo"
        ),
        title=(
            "External numerical weather prediction, elevation-downscaled"
            if is_forecast else
            "ERA5 reanalysis hourly series, elevation-downscaled"
        ),
        access_status="live",
        spatial_resolution=(
            "model native about 2 to 25 km, downscaled to the requested point "
            "elevation"
        ),
        temporal_resolution="hourly",
        geographic_coverage=f"{n_points} sampled point(s) in the study area",
        temporal_coverage=(
            f"{series.times[0]} to {series.times[-1]}" if series.times else "unknown"
        ),
        crs="EPSG:4326",
        licence="Open-Meteo non-commercial free use; underlying data CC BY 4.0",
        citation=(
            "Zippenfenig, P. Open-Meteo.com Weather API."
            if is_forecast else
            "Hersbach, H. et al. ERA5 hourly data on single levels, Copernicus "
            "Climate Change Service, served via Open-Meteo."
        ),
        url=gcfg.OPEN_METEO_FORECAST if is_forecast else gcfg.OPEN_METEO_ARCHIVE,
        variables=sorted(series.variables),
        n_records=series.n_hours * max(n_points, 1),
        extra={
            "units": {k: UNITS.get(k, "?") for k in series.variables},
            "requested_elevation_m": series.requested_elevation_m,
            "model_elevation_m": series.model_elevation_m,
            "label": series.label,
            "n_points": n_points,
        },
    )
    rec.add_step(
        f"Requested {len(series.variables)} hourly variables for "
        f"{n_points} point(s) over {series.n_hours} hours"
    )
    if series.requested_elevation_m is not None:
        rec.add_step(
            f"Requested elevation downscaling to "
            f"{series.requested_elevation_m:.0f} m; provider reports a model "
            f"elevation of {series.model_elevation_m} m"
        )
    rec.add_step("Wind converted to m/s; snowfall reported in cm, snow depth in m")
    if sampling_note:
        rec.add_step(sampling_note)

    if is_forecast:
        rec.add_limitation(
            "This is an EXTERNAL FORECAST PRODUCT, not a GEOFF prediction. "
            "GEOFF downscales and repartitions it, and labels its own derived "
            "quantities separately wherever they appear."
        )
        rec.add_limitation(
            "Even a 2 km model smooths the ridges and side valleys that "
            "control local snowfall in the Beas valley. Point forecasts carry "
            "orographic error that elevation downscaling reduces but cannot "
            "remove."
        )
    else:
        rec.add_limitation(
            "A reanalysis is a numerical model constrained by assimilated "
            "observations, not a measurement. Over the western Himalaya the "
            "assimilated station network is sparse, so ERA5 is weakly "
            "constrained here and its snowfall carries large, spatially "
            "correlated bias."
        )
    rec.add_limitation(
        "The provider's free tier is rate limited, so dense spatial coverage "
        "is sampled rather than queried per grid cell. Fields between sample "
        "points are interpolated, and interpolation is not observation."
    )
    rec.add_limitation(
        "Provider snowfall is itself a model partition of precipitation. "
        "GEOFF recomputes phase independently with the Jennings bivariate "
        "method and reports both, rather than trusting either blindly."
    )
    return rec
