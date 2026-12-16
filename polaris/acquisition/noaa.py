"""NOAA Storm Events Database access.

Storm Events is the label source for the supervised task when POLARIS runs
against live data. It is a *report-based* archive compiled from National
Weather Service records, which carries a well-known bias: impacts in populated
places are more likely to be reported than identical impacts in empty ones.

That bias is the single largest threat to the central hypothesis, because
population is also an input feature. POLARIS therefore does three things rather
than ignoring it: records the bias as a dataset limitation, exposes a
population-only confound probe model (Model Z), and reports the probe's score
next to Models A, B and C in every evaluation table.
"""
from __future__ import annotations

import gzip
import io
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np
import pandas as pd

import config
from polaris.utilities.caching import disk_cache
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance
from .base import AcquisitionResult, Provider

log = get_logger("acquisition.noaa")

# Event types in Storm Events that constitute a winter hazard for this study.
WINTER_EVENT_TYPES = (
    "Winter Storm", "Winter Weather", "Ice Storm", "Heavy Snow", "Blizzard",
    "Cold/Wind Chill", "Extreme Cold/Wind Chill", "Frost/Freeze", "Sleet",
    "Lake-Effect Snow", "Freezing Fog", "High Wind", "Strong Wind",
)

STORM_EVENTS_LIMITATIONS = [
    "Report-based archive: an impact is recorded only if it was observed and "
    "reported, so reporting probability increases with population density and "
    "with the presence of NWS spotters. Population is also a model feature, "
    "which makes it a confounder rather than a nuisance.",
    "Event geometry is often a county polygon or a single point, not the actual "
    "footprint of damage, so assignment to a 5 km analysis cell introduces "
    "substantial spatial error.",
    "Damage estimates are inconsistently populated and use mixed units "
    "(K/M suffixes), and absence of a damage figure does not mean zero damage.",
    "Narrative-derived event typing changes over time as NWS practice changes, "
    "so multi-decade comparisons are not like for like.",
]


@dataclass
class StormEventRecord:
    event_id: str
    event_type: str
    begin_date: str
    end_date: str
    lon: float
    lat: float
    state: str = ""
    county: str = ""
    deaths: int = 0
    injuries: int = 0
    damage_property_usd: float = 0.0
    magnitude: float | None = None
    source: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _parse_damage(value: Any) -> float:
    """Storm Events encodes damage as e.g. '2.50K' or '1.2M'."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return 0.0
    s = str(value).strip().upper()
    if not s or s in ("0", "0.00"):
        return 0.0
    mult = 1.0
    if s.endswith("K"):
        mult, s = 1e3, s[:-1]
    elif s.endswith("M"):
        mult, s = 1e6, s[:-1]
    elif s.endswith("B"):
        mult, s = 1e9, s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return 0.0


class NoaaStormEventsProvider(Provider):
    """Fetches and filters the NOAA Storm Events details CSV for a year."""

    provider_id = "noaa_storm_events"
    organisation = "NOAA National Centers for Environmental Information"

    def availability(self) -> tuple[bool, str]:
        if config.DATA_MODE == "synthetic":
            return False, "POLARIS_DATA_MODE=synthetic: network access disabled by configuration"
        try:
            import requests  # noqa: F401
        except Exception:
            return False, "requests is not installed"
        return True, "ready"

    @disk_cache("noaa_storm_index")
    def _list_year_files(self) -> list[str]:
        resp = self.http_get(config.NOAA_STORM_EVENTS_BASE)
        if resp is None:
            return []
        import re

        return sorted(set(re.findall(r'StormEvents_details-[^"\'> ]+\.csv\.gz', resp.text)))

    @disk_cache("noaa_storm_year")
    def _fetch_year(self, year: int) -> pd.DataFrame | None:
        files = self._list_year_files()
        match = [f for f in files if f"_d{year}_" in f]
        if not match:
            log.warning("no Storm Events file listed for %d", year)
            return None
        url = config.NOAA_STORM_EVENTS_BASE + match[-1]
        resp = self.http_get(url, stream=True)
        if resp is None:
            return None
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(resp.content)) as gz:
                df = pd.read_csv(gz, low_memory=False)
            log.info("Storm Events %d: %d rows from %s", year, len(df), match[-1])
            return df
        except Exception as exc:
            log.warning("failed to parse Storm Events %d: %s", year, exc)
            return None

    def fetch(
        self,
        bbox: Sequence[float] | None = None,
        start: str | None = None,
        end: str | None = None,
        event_types: Sequence[str] = WINTER_EVENT_TYPES,
        **_: Any,
    ) -> AcquisitionResult | None:
        if bbox is None or start is None or end is None:
            raise ValueError("bbox, start and end are required")
        t0, t1 = pd.Timestamp(start), pd.Timestamp(end)
        years = sorted({t0.year, t1.year})

        frames = []
        for y in years:
            df = self._fetch_year(y)
            if df is not None:
                frames.append(df)
        if not frames:
            self.unavailable(
                dataset_id="noaa__storm_events",
                title="NOAA Storm Events Database (details)",
                reason=f"no Storm Events data retrievable for year(s) {years}",
                limitations=list(STORM_EVENTS_LIMITATIONS),
            )
            return None

        raw = pd.concat(frames, ignore_index=True)
        n_raw = len(raw)

        cols = {c.upper(): c for c in raw.columns}
        lat_col = cols.get("BEGIN_LAT")
        lon_col = cols.get("BEGIN_LON")
        type_col = cols.get("EVENT_TYPE")
        if not all([lat_col, lon_col, type_col]):
            self.unavailable(
                dataset_id="noaa__storm_events",
                title="NOAA Storm Events Database (details)",
                reason="retrieved CSV lacks expected columns (schema change)",
                limitations=list(STORM_EVENTS_LIMITATIONS),
            )
            return None

        df = raw.copy()
        df["_begin"] = pd.to_datetime(
            df[cols["BEGIN_YEARMONTH"]].astype(str) + df[cols["BEGIN_DAY"]].astype(str).str.zfill(2),
            format="%Y%m%d", errors="coerce",
        ) if "BEGIN_YEARMONTH" in cols and "BEGIN_DAY" in cols else pd.NaT

        w, s, e, n = (float(v) for v in bbox)
        mask = (
            df[type_col].isin(list(event_types))
            & df[lat_col].between(s, n)
            & df[lon_col].between(w, e)
        )
        if df["_begin"].notna().any():
            mask &= df["_begin"].between(t0, t1)
        sel = df[mask]

        records: list[StormEventRecord] = []
        for _, r in sel.iterrows():
            records.append(
                StormEventRecord(
                    event_id=str(r.get(cols.get("EVENT_ID", ""), "")),
                    event_type=str(r[type_col]),
                    begin_date=str(r.get("_begin", "")),
                    end_date=str(r.get(cols.get("END_DATE_TIME", ""), "")),
                    lon=float(r[lon_col]),
                    lat=float(r[lat_col]),
                    state=str(r.get(cols.get("STATE", ""), "")),
                    county=str(r.get(cols.get("CZ_NAME", ""), "")),
                    deaths=int(r.get(cols.get("DEATHS_DIRECT", ""), 0) or 0),
                    injuries=int(r.get(cols.get("INJURIES_DIRECT", ""), 0) or 0),
                    damage_property_usd=_parse_damage(r.get(cols.get("DAMAGE_PROPERTY", ""))),
                    magnitude=(
                        float(r[cols["MAGNITUDE"]])
                        if "MAGNITUDE" in cols and pd.notna(r[cols["MAGNITUDE"]])
                        else None
                    ),
                    source=str(r.get(cols.get("SOURCE", ""), "")),
                )
            )

        rec = DatasetProvenance(
            dataset_id="noaa__storm_events",
            provider=self.organisation,
            title="NOAA Storm Events Database (details)",
            access_status="live",
            spatial_resolution="point or county polygon (variable, often tens of km)",
            temporal_resolution="per event episode",
            geographic_coverage=f"bbox {list(bbox)} (EPSG:4326), United States only",
            temporal_coverage=f"{start}/{end}",
            crs="EPSG:4326",
            licence="US Government public domain",
            citation=(
                "NOAA National Centers for Environmental Information, Storm Events "
                "Database, https://www.ncei.noaa.gov/stormevents/"
            ),
            url=config.NOAA_STORM_EVENTS_BASE,
            variables=["event_type", "begin_date", "deaths", "injuries", "damage_property_usd"],
            n_records=len(records),
            limitations=list(STORM_EVENTS_LIMITATIONS),
        )
        rec.add_step(f"Downloaded details CSV for year(s) {years} ({n_raw} rows total)")
        rec.add_step(
            f"Filtered to {len(event_types)} winter-relevant event types within bbox "
            f"and {start}..{end}, leaving {len(records)} events"
        )
        if not records:
            rec.access_status = "unavailable"
            rec.failure_reason = (
                "no winter events reported in this bbox and window; the supervised "
                "task has no positive labels and cannot be fit"
            )
        self.ledger.register(rec, replace=True)
        if not records:
            return None
        return AcquisitionResult(payload=records, provenance=rec)


def rasterise_events(
    grid, records: Sequence[StormEventRecord], radius_cells: int = 2
) -> tuple[np.ndarray, np.ndarray]:
    """Convert point event reports into a cell-level label field.

    Returns (binary disruption, intensity). A report is spread over a disc of
    ``radius_cells`` because Storm Events point geometry is a coarse locator
    rather than a damage footprint. The intensity channel accumulates a
    log-scaled consequence score from casualties and property damage.

    This smoothing is a modelling choice with consequences: it inflates the
    positive class and induces short-range spatial autocorrelation in the
    labels, which is precisely why evaluation uses buffered spatial blocks.
    """
    lab = np.zeros(grid.shape, dtype=float)
    inten = np.zeros(grid.shape, dtype=float)
    if not records:
        return lab, inten

    lons = np.array([r.lon for r in records], dtype=float)
    lats = np.array([r.lat for r in records], dtype=float)
    rows, cols = grid.lonlat_to_rowcol(lons, lats)

    for k, r in enumerate(records):
        rr, cc = int(rows[k]), int(cols[k])
        if rr < 0 or cc < 0:
            continue
        severity = (
            3.0 * r.deaths + 1.0 * r.injuries
            + np.log10(max(r.damage_property_usd, 1.0))
        )
        r0, r1 = max(0, rr - radius_cells), min(grid.n_rows, rr + radius_cells + 1)
        c0, c1 = max(0, cc - radius_cells), min(grid.n_cols, cc + radius_cells + 1)
        yy, xx = np.ogrid[r0:r1, c0:c1]
        dist2 = (yy - rr) ** 2 + (xx - cc) ** 2
        disc = dist2 <= radius_cells**2
        lab[r0:r1, c0:c1][disc] = 1.0
        inten[r0:r1, c0:c1][disc] += severity
    return lab, inten
