r"""Ground station observations from NOAA GHCN-Daily.

Correcting a claim GEOFF made about itself
------------------------------------------
GEOFF previously stated, in its own Data Observatory and limitations
document, that *no ground weather station in the upper Beas valley is
reachable*. That was wrong, and it was never checked. The NOAA GHCN-Daily
archive is openly downloadable with no key, and it holds three stations
inside or adjacent to the study area:

====================  =========  ==========  =============================
Station               Elevation  Distance    Position
====================  =========  ==========  =============================
MANALI                2,039 m    4 km        Beas valley floor
KOTHI OBSY            2,438 m    9 km        Beas valley, below Rohtang
KOKSAR OBSY           3,204 m    20 km       **North of Rohtang**, Lahaul
====================  =========  ==========  =============================

The real limitation is different and narrower than the one claimed: their
records hold **precipitation only and end in 1970**. They therefore cannot
validate a 2024 hindcast, which is what the original claim was reaching for.
What they can do is establish an **observed precipitation climatology and an
observed elevation gradient** for this valley, which GEOFF had declared
impossible in a separate limitation.

What the records show
---------------------
The three stations do not lie on one gradient, because the study area spans
a major climatic divide. The Pir Panjal crest at Rohtang Pass separates the
monsoon-and-western-disturbance regime of the Beas valley from the
semi-arid trans-Himalayan regime of Lahaul.

Winter (December to March) mean monthly precipitation, full record:

* Kothi, 2,438 m, south of the pass: **199 mm**, from 15 to 16 samples per
  calendar month
* Koksar, 3,204 m, north of the pass: **169 mm**, from 13 to 14 samples

That is a **decrease of about 15% over 766 m of ascent**, roughly −20% per
kilometre, across the divide. Both ends are well sampled, so this is a
defensible observed figure.

The Manali station record is far too thin to anchor the low end: one to
three complete months per calendar month. Its apparent +116% step up to
Kothi implies +291% per kilometre, which is not credible from two samples
and is reported as unusable rather than adopted.

Consequence for GEOFF
---------------------
GEOFF applies no orographic precipitation enhancement by default, and that
assumption now has observational support for the upper part of the study
area rather than being an admission of ignorance. More importantly, a
**positive** enhancement of the kind the scenario lab explores would be
wrong in the wrong direction north of Rohtang, where the observations show
precipitation falling with height.
"""
from __future__ import annotations

import collections
import json
import math
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

import geoff_config as gcfg
from polaris.utilities.logging_setup import get_logger
from . import budget

log = get_logger("geoff.sources.stations")

GHCN_STATIONS_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt"
GHCN_DLY_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/{sid}.dly"

#: The Pir Panjal crest at Rohtang Pass. Stations north of this latitude in
#: the study area sit in the Lahaul rain shadow and belong to a different
#: precipitation regime; GEOFF keeps the two apart rather than fitting one
#: gradient across a climatic divide.
ROHTANG_CREST_LAT = 32.372


@dataclass
class Station:
    """One GHCN station and its record."""

    sid: str
    name: str
    lat: float
    lon: float
    elevation_m: float
    distance_km: float = 0.0
    monthly: dict[int, list[float]] = field(default_factory=dict)
    first_year: int | None = None
    last_year: int | None = None
    elements: list[str] = field(default_factory=list)

    @property
    def regime(self) -> str:
        return ("lahaul (north of Rohtang, rain shadow)"
                if self.lat >= ROHTANG_CREST_LAT
                else "beas valley (south of Rohtang)")

    def monthly_mean(self, month: int) -> float:
        vals = self.monthly.get(month, [])
        return float(np.mean(vals)) if vals else float("nan")

    def samples(self, month: int) -> int:
        return len(self.monthly.get(month, []))

    def winter_mean(self, months: tuple[int, ...] = (12, 1, 2, 3)) -> float:
        vals = [v for m in months for v in self.monthly.get(m, [])]
        return float(np.mean(vals)) if vals else float("nan")

    def winter_samples(self, months: tuple[int, ...] = (12, 1, 2, 3)) -> int:
        return sum(len(self.monthly.get(m, [])) for m in months)

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.sid, "name": self.name,
            "elevation_m": self.elevation_m,
            "distance_km": round(self.distance_km, 1),
            "regime": self.regime,
            "record": (f"{self.first_year}-{self.last_year}"
                       if self.first_year else "no data"),
            "elements": self.elements,
            "winter_mean_monthly_mm": (
                round(self.winter_mean(), 1)
                if np.isfinite(self.winter_mean()) else None
            ),
            "winter_samples": self.winter_samples(),
        }


def _cache(name: str) -> Path:
    return gcfg.GEOFF_CACHE / name


def _download(url: str, dest: Path, timeout: float = 90.0) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        return True
    budget.check("noaa-ghcn")
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": gcfg.USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        budget.record("noaa-ghcn")
        return True
    except Exception as exc:
        budget.record("noaa-ghcn")
        log.warning("GHCN download failed for %s: %s", url, exc)
        return False


def find_stations(
    area=None, max_km: float = 60.0, limit: int = 12
) -> list[Station]:
    """Find GHCN stations near a study area, nearest first."""
    area = area or gcfg.STUDY_AREAS[gcfg.DEFAULT_STUDY_AREA]
    inv = _cache("ghcnd-stations.txt")
    if not _download(GHCN_STATIONS_URL, inv):
        return []

    clon, clat = area.centre
    found: list[Station] = []
    with inv.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                sid = line[0:11].strip()
                lat = float(line[12:20])
                lon = float(line[21:30])
                elev = float(line[31:37])
                name = line[41:71].strip()
            except ValueError:
                continue
            # cheap planar distance; the search radius is small enough that
            # the error is far below the station spacing
            d = math.hypot(
                (lon - clon) * 111.32 * math.cos(math.radians(clat)),
                (lat - clat) * 110.54,
            )
            if d <= max_km:
                found.append(Station(sid=sid, name=name, lat=lat, lon=lon,
                                     elevation_m=elev, distance_km=d))
    found.sort(key=lambda s: s.distance_km)
    log.info("found %d GHCN stations within %.0f km", len(found), max_km)
    return found[:limit]


def load_record(station: Station, min_days: int = 25) -> Station:
    """Download and parse a station's daily record into monthly totals.

    ``min_days`` requires a month to be essentially complete before its
    total is used. A month with ten reporting days would otherwise enter the
    climatology as a dry month, which is a data gap masquerading as weather.
    """
    dest = _cache(f"ghcn_{station.sid}.dly")
    if not _download(GHCN_DLY_URL.format(sid=station.sid), dest):
        return station

    monthly: dict[int, list[float]] = collections.defaultdict(list)
    years: set[int] = set()
    elements: set[str] = set()
    try:
        with dest.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                element = line[17:21]
                elements.add(element)
                if element != "PRCP":
                    continue
                year = int(line[11:15])
                month = int(line[15:17])
                total, ndays = 0.0, 0
                for d in range(31):
                    off = 21 + d * 8
                    raw = line[off:off + 5]
                    qflag = line[off + 6:off + 7]
                    try:
                        val = int(raw)
                    except ValueError:
                        continue
                    if val == -9999 or qflag.strip():
                        continue
                    total += val / 10.0      # tenths of mm
                    ndays += 1
                if ndays >= min_days:
                    monthly[month].append(total)
                    years.add(year)
    except Exception as exc:
        log.warning("failed to parse %s: %s", station.sid, exc)
        return station

    station.monthly = dict(monthly)
    station.elements = sorted(elements)
    if years:
        station.first_year, station.last_year = min(years), max(years)
    return station


def valley_stations(area=None) -> list[Station]:
    """The stations inside the study area, with their records loaded."""
    area = area or gcfg.STUDY_AREAS[gcfg.DEFAULT_STUDY_AREA]
    w, s, e, n = area.bbox
    out = []
    for st in find_stations(area, max_km=60.0):
        inside = w <= st.lon <= e and s <= st.lat <= n
        if inside or st.distance_km <= 25.0:
            out.append(load_record(st))
    return [st for st in out if st.monthly]


def observed_precipitation_gradient(
    stations: list[Station], months: tuple[int, ...] = (12, 1, 2, 3),
    min_samples: int = 8,
) -> dict[str, Any]:
    """Derive an observed precipitation gradient, keeping regimes apart.

    Returns a result per regime rather than one fitted line. Fitting a
    single gradient across the Rohtang crest averages a monsoon-influenced
    valley with a trans-Himalayan rain shadow and produces a number that
    describes neither.
    """
    usable, thin = [], []
    for st in stations:
        (usable if st.winter_samples(months) >= min_samples else thin).append(st)

    by_regime: dict[str, list[Station]] = collections.defaultdict(list)
    for st in usable:
        by_regime[st.regime].append(st)

    result: dict[str, Any] = {
        "months": list(months),
        "stations_used": [st.summary() for st in usable],
        "stations_excluded_thin_record": [
            {**st.summary(),
             "why": (f"only {st.winter_samples(months)} complete winter "
                     f"months; {min_samples} required")}
            for st in thin
        ],
        "regimes": {},
    }

    # the cross-divide comparison, which is the defensible observed figure
    south = [st for st in usable if st.lat < ROHTANG_CREST_LAT]
    north = [st for st in usable if st.lat >= ROHTANG_CREST_LAT]
    if south and north:
        s_hi = max(south, key=lambda st: st.elevation_m)
        n_lo = min(north, key=lambda st: st.elevation_m)
        dz = n_lo.elevation_m - s_hi.elevation_m
        p0, p1 = s_hi.winter_mean(months), n_lo.winter_mean(months)
        if dz > 0 and p0 > 0:
            pct_per_km = 100.0 * (p1 - p0) / p0 / (dz / 1000.0)
            result["cross_divide"] = {
                "from": s_hi.summary(), "to": n_lo.summary(),
                "delta_m": round(dz),
                "change_pct": round(100.0 * (p1 - p0) / p0, 1),
                "gradient_pct_per_km": round(pct_per_km, 1),
                "interpretation": (
                    f"Winter precipitation FALLS by "
                    f"{abs(100.0 * (p1 - p0) / p0):.0f}% between "
                    f"{s_hi.name.strip()} at {s_hi.elevation_m:.0f} m and "
                    f"{n_lo.name.strip()} at {n_lo.elevation_m:.0f} m, "
                    f"about {pct_per_km:+.0f}% per kilometre. The two sit on "
                    "opposite sides of the Pir Panjal crest at Rohtang Pass, "
                    "so this is a rain-shadow effect crossing a climatic "
                    "divide rather than a simple elevation gradient."
                ),
            }

    for regime, sts in by_regime.items():
        rows = [{"name": st.name.strip(), "elevation_m": st.elevation_m,
                 "winter_mean_mm": round(st.winter_mean(months), 1),
                 "samples": st.winter_samples(months)} for st in sts]
        entry: dict[str, Any] = {"stations": rows}
        if len(sts) >= 2:
            z = np.array([st.elevation_m for st in sts], dtype=float)
            p = np.array([st.winter_mean(months) for st in sts], dtype=float)
            slope = float(np.polyfit(z, p, 1)[0])
            entry["gradient_mm_per_km"] = round(slope * 1000.0, 1)
            entry["gradient_pct_per_km"] = round(
                100.0 * slope * 1000.0 / float(p.mean()), 1)
        else:
            entry["note"] = (
                "Only one usable station in this regime, so no within-regime "
                "gradient can be fitted."
            )
        result["regimes"][regime] = entry

    result["conclusion"] = (
        "GEOFF applies no orographic precipitation enhancement by default. "
        "These observations support that for the upper study area and go "
        "further: north of Rohtang, winter precipitation decreases with "
        "height, so a positive enhancement would be wrong in the wrong "
        "direction there."
    )
    result["limitations"] = [
        "Records are precipitation only and end in 1970, so they establish "
        "a climatology, not a basis for validating a present-day forecast.",
        "Snowfall is not recorded separately, so the gauge totals are water "
        "equivalent and say nothing about phase.",
        "High-altitude gauges under-catch snow in wind, typically by tens "
        "of percent, so the Koksar figure is more likely understated than "
        "overstated and the real cross-divide contrast may be smaller.",
    ]
    return result


def provenance() -> dict[str, Any]:
    return {
        "provider": "NOAA National Centers for Environmental Information",
        "dataset": "Global Historical Climatology Network Daily (GHCN-Daily)",
        "variables": ["PRCP (daily precipitation, tenths of mm)"],
        "licence": "US Government open data, public domain",
        "access": "direct HTTP download, no key",
        "spatial_resolution": "point",
        "temporal_resolution": "daily",
    }
