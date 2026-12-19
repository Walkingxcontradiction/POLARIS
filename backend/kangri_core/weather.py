"""Weather pipeline: live Open-Meteo forecast, a real observation cross-check and
the bundled forecast snapshot as an explicit fallback.

Two different things live here and are never mixed:

* **LiveWeather** fetches the Open-Meteo forecast at request time (cached in
  process for a few minutes) and the latest METAR observation from Srinagar
  airport as an independent, real weather observation. If either fetch fails,
  the failure is reported, never hidden.
* **WeatherService** exposes the engine's forecast payload and its freshness.
  The engine itself decides whether the payload came from the live fetch or
  from the bundled snapshot (``source: "live" | "snapshot"``).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
METAR_URL = "https://aviationweather.gov/api/data/metar"
#: Second, independent METAR route: NOAA's raw station file (plain text). Used
#: only when the aviationweather.gov JSON API cannot be reached.
METAR_TGFTP_URL = "https://tgftp.nws.noaa.gov/data/observations/metar/stations/{icao}.TXT"
#: Published station facts for VISR (AIP India): used when the raw file path is
#: taken, because that file carries no coordinates.
VISR_FACTS = {"name": "Srinagar Intl", "lat": 33.987, "lon": 74.774, "elev": 1655}
#: Srinagar International Airport (VISR): the nearest station that publishes a
#: routine weather observation. It is a real observation, but at 1,655 m in the
#: valley, not at Gulmarg (2,650 m).
OBSERVATION_STATION = "VISR"
LIVE_HOURLY = (
    "temperature_2m", "relative_humidity_2m", "precipitation", "snowfall",
    "snow_depth", "freezing_level_height", "wind_speed_10m", "wind_gusts_10m",
    "cloud_cover", "weather_code",
)
LIVE_TTL_S = float(os.environ.get("KANGRI_LIVE_TTL_S", "900"))
LIVE_FAIL_TTL_S = float(os.environ.get("KANGRI_LIVE_FAIL_TTL_S", "60"))
LIVE_TIMEOUT_S = float(os.environ.get("KANGRI_LIVE_TIMEOUT_S", "4"))


def live_enabled() -> bool:
    """Live network fetches are on by default; set KANGRI_LIVE_WEATHER=0 to force the snapshot."""
    return os.environ.get("KANGRI_LIVE_WEATHER", "1").strip().lower() not in ("0", "false", "off", "no")


def _get_json(url: str, params: dict[str, Any], timeout: float) -> Any:
    req = urllib.request.Request(
        url + "?" + urllib.parse.urlencode(params),
        headers={
            "User-Agent": "KangriNAV/1.0 (Gulmarg winter-emergency simulation demo)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed public URLs
        return json.loads(resp.read().decode("utf-8"))


def _get_text(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "KangriNAV/1.0 (simulation demo)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed public URL
        return resp.read().decode("utf-8", "replace")


_TEMP_RE = re.compile(r"(?:^|\s)(M?\d{2})/(M?\d{2})?(?=\s|$)")
_WIND_RE = re.compile(r"(?:^|\s)(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?KT(?=\s|$)")
_TIME_RE = re.compile(r"(?:^|\s)(\d{2})(\d{2})(\d{2})Z(?=\s|$)")


def parse_metar(raw: str, header_time: str | None = None) -> dict[str, Any]:
    """Minimal METAR decode: time, temperature, dew point, wind. Missing groups are None."""
    out: dict[str, Any] = {"temp": None, "dewp": None, "wdir": None, "wspd": None, "reportTime": None}

    def _t(x: str | None) -> float | None:
        if not x:
            return None
        return -float(x[1:]) if x.startswith("M") else float(x)

    m = _TEMP_RE.search(raw)
    if m:
        out["temp"], out["dewp"] = _t(m.group(1)), _t(m.group(2))
    m = _WIND_RE.search(raw)
    if m:
        out["wdir"] = m.group(1)
        out["wspd"] = int(m.group(2))
    if header_time:  # "2026/12/19 05:30" from the NOAA station file
        try:
            d = dt.datetime.strptime(header_time.strip(), "%Y/%m/%d %H:%M").replace(tzinfo=dt.timezone.utc)
            out["reportTime"] = d.isoformat(timespec="seconds")
        except ValueError:
            pass
    return out


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(h)))


class LiveWeather:
    """Fetches and caches the live forecast and the latest METAR observation."""

    def __init__(self, lat: float, lng: float, elevation_m: float) -> None:
        self.lat = float(lat)
        self.lng = float(lng)
        self.elevation_m = float(elevation_m)
        self._lock = threading.Lock()
        self._series: dict[str, Any] | None = None
        self._series_at = 0.0
        self._series_err: str | None = None
        self._obs: dict[str, Any] | None = None
        self._obs_at = 0.0
        self._obs_err: str | None = None

    @staticmethod
    def _stale(at: float, ttl: float) -> bool:
        return at <= 0.0 or (time.monotonic() - at) > ttl

    def series(self) -> tuple[dict[str, Any] | None, str | None]:
        """The live Open-Meteo hourly series in the bundled snapshot's schema."""
        with self._lock:
            ttl = LIVE_TTL_S if self._series is not None else LIVE_FAIL_TTL_S
            if not self._stale(self._series_at, ttl):
                return self._series, self._series_err
            try:
                data = _get_json(OPEN_METEO_URL, {
                    "latitude": self.lat, "longitude": self.lng,
                    "elevation": self.elevation_m,
                    "hourly": ",".join(LIVE_HOURLY),
                    "current": "temperature_2m,relative_humidity_2m,snow_depth,precipitation,weather_code,cloud_cover,wind_speed_10m",
                    "past_days": 1, "forecast_days": 7, "timezone": "UTC",
                    "wind_speed_unit": "ms", "temperature_unit": "celsius",
                    "precipitation_unit": "mm",
                }, LIVE_TIMEOUT_S)
                h = data.get("hourly") or {}
                times = list(h.get("time") or [])
                if not times:
                    raise ValueError("Open-Meteo returned no hourly series")
                variables = {k: list(h.get(k) or []) for k in LIVE_HOURLY}
                fingerprint = hashlib.sha256(
                    json.dumps({"times": times, "variables": variables},
                               sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()[:16]
                fetched = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                self._series = {
                    "provider": f"Open-Meteo (national NWP models), at Gulmarg town {int(round(self.elevation_m)):,} m",
                    "label": f"LIVE OPEN-METEO FORECAST (fetched {fetched})",
                    "fingerprint": fingerprint,
                    "is_stale": False,
                    "period": f"{times[0]} to {times[-1]}",
                    "requested_elevation_m": self.elevation_m,
                    "model_elevation_m": data.get("elevation"),
                    "retrieved_at_utc": fetched,
                    "timezone": "UTC",
                    "times": times,
                    "variables": variables,
                    "units": data.get("hourly_units") or {},
                    "source": "live",
                }
                self._series_err = None
            except Exception as exc:  # noqa: BLE001 - any fetch/parse failure falls back, reported
                self._series = None
                self._series_err = f"{type(exc).__name__}: {exc}"[:240]
            self._series_at = time.monotonic()
            return self._series, self._series_err

    def observation(self) -> dict[str, Any] | None:
        """Latest METAR observation at Srinagar airport (VISR). Real weather, not Gulmarg."""
        with self._lock:
            ttl = LIVE_TTL_S if self._obs is not None else LIVE_FAIL_TTL_S
            if not self._stale(self._obs_at, ttl):
                return self._obs
            try:
                route = "aviationweather.gov METAR (NOAA/NWS)"
                try:
                    data = _get_json(METAR_URL, {"ids": OBSERVATION_STATION, "format": "json", "hours": "3"},
                                     LIVE_TIMEOUT_S)
                    row = data[0] if isinstance(data, list) and data else None
                    if not isinstance(row, dict):
                        raise ValueError("no METAR returned")
                except Exception as first:  # noqa: BLE001 - try the second, independent route
                    text = _get_text(METAR_TGFTP_URL.format(icao=OBSERVATION_STATION), LIVE_TIMEOUT_S)
                    lines = [ln for ln in text.splitlines() if ln.strip()]
                    if len(lines) < 2 or not lines[1].startswith(OBSERVATION_STATION):
                        raise ValueError(f"no METAR from either route ({type(first).__name__})") from first
                    row = {**parse_metar(lines[1], lines[0]), "rawOb": lines[1].strip(),
                           "icaoId": OBSERVATION_STATION, **VISR_FACTS}
                    route = "NOAA tgftp raw METAR file (NWS)"
                lat, lon = row.get("lat"), row.get("lon")
                dist = None
                if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                    dist = round(haversine_km(self.lat, self.lng, float(lat), float(lon)), 1)
                self._obs = {
                    "kind": "observation",
                    "source": route,
                    "station": row.get("name") or "Srinagar airport",
                    "icao": row.get("icaoId") or OBSERVATION_STATION,
                    "lat": lat, "lng": lon,
                    "elevation_m": row.get("elev"),
                    "distance_km": dist,
                    "observed_at_utc": row.get("reportTime") or row.get("obsTime"),
                    "temperature_c": row.get("temp"),
                    "dewpoint_c": row.get("dewp"),
                    "wind": row.get("wdir"),
                    "wind_speed_kt": row.get("wspd"),
                    "visibility_raw": row.get("visib"),
                    "weather": row.get("wxString") or "",
                    "flight_category": row.get("fltCat"),
                    "raw_report": row.get("rawOb"),
                    "note": (
                        "Real weather observation, but from Srinagar airport (1,655 m, in the valley) - "
                        "not at Gulmarg town (2,650 m). Shown only as an independent cross-check."
                    ),
                }
                self._obs_err = None
            except Exception as exc:  # noqa: BLE001 - observation is optional, failure reported
                self._obs = None
                self._obs_err = f"{type(exc).__name__}: {exc}"[:240]
            self._obs_at = time.monotonic()
            return self._obs

    def observation_error(self) -> str | None:
        return self._obs_err


class WeatherService:
    """Exposes the engine's forecast payload (live if reachable, else the bundled
    snapshot), its freshness and where it came from."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def forecast(self) -> dict[str, Any]:
        payload = self.engine.forecast_public() or {"available": False}
        return payload

    def snapshot_facts(self) -> dict[str, Any]:
        m = getattr(self.engine, "meta", {}) or {}
        f = m.get("forecast") or {}
        return {
            "provider": f.get("provider"),
            "label": f.get("label"),
            "fingerprint": f.get("fingerprint"),
            "is_stale": f.get("is_stale"),
            "period": f.get("period"),
            "requested_elevation_m": f.get("requested_elevation_m"),
        }

    def freshness(self) -> dict[str, Any]:
        f = self.forecast()
        cur = f.get("current") or {}
        return {
            "available": bool(f.get("available")),
            "source": f.get("source"),
            "is_stale": f.get("is_stale"),
            "current_time": cur.get("time"),
            "snowfall_cm": cur.get("snowfall_cm"),
            "snow_depth_m": cur.get("snow_depth_m"),
            "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        }

    def snowline(self) -> dict[str, Any] | None:
        f = self.forecast()
        if not isinstance(f, dict) or f.get("snowline_m") is None:
            return None
        return {"snowline_m": f.get("snowline_m"), "basis": f.get("snowline_basis")}
