"""Weather ingestion: parsing, freshness classification and failure handling."""
from __future__ import annotations

import datetime as dt
import urllib.error

import pytest

from kangri_core import freshness as fr
from kangri_core import weather as w

NOW = dt.datetime(2026, 12, 19, 6, 0, tzinfo=dt.timezone.utc)


def test_metar_parser_negative_temperatures_and_wind():
    r = w.parse_metar("VISR 190530Z 00000KT 2000 BR NSC M02/M03 Q1029 NOSIG", "2026/12/19 05:30")
    assert r["temp"] == -2.0 and r["dewp"] == -3.0
    assert r["wdir"] == "000" and r["wspd"] == 0
    assert r["reportTime"].startswith("2026-12-19T05:30")


def test_metar_parser_missing_groups_are_none():
    r = w.parse_metar("VISR 190530Z NIL")
    assert r["temp"] is None and r["wspd"] is None


def test_metar_parser_variable_wind_and_gust():
    r = w.parse_metar("VISR 190430Z VRB02G15KT 4000 BR 04/00 Q1032")
    assert r["wdir"] == "VRB" and r["wspd"] == 2 and r["temp"] == 4.0


def test_haversine_known_distance_srinagar_gulmarg():
    d = w.haversine_km(34.04897, 74.39212, 33.987, 74.774)
    assert 34.0 < d < 36.5  # ~35 km straight line


def test_live_snapshot_within_window_is_cached_not_live():
    s = fr.forecast_status(source="snapshot", retrieved_at_utc="2026-12-19T01:00:00+00:00",
                           window_start="2026-12-18T00:00", window_end="2026-12-25T23:00", now=NOW)
    assert s["status"] == fr.CACHED


def test_snapshot_older_than_24h_is_stale():
    s = fr.forecast_status(source="snapshot", retrieved_at_utc="2026-12-16T05:41:06+00:00",
                           window_start="2026-12-14T00:00", window_end="2026-12-22T23:00", now=NOW)
    assert s["status"] == fr.STALE and s["reasons"]


def test_snapshot_outside_window_is_stale():
    s = fr.forecast_status(source="snapshot", retrieved_at_utc="2026-12-19T05:00:00+00:00",
                           window_start="2026-12-01T00:00", window_end="2026-12-08T23:00", now=NOW)
    assert s["status"] == fr.STALE and not s["now_in_window"]


def test_live_forecast_covering_now_is_live():
    s = fr.forecast_status(source="live", retrieved_at_utc="2026-12-19T05:58:00+00:00",
                           window_start="2026-12-18T00:00", window_end="2026-12-25T23:00", now=NOW)
    assert s["status"] == fr.LIVE


@pytest.mark.parametrize("age_min,expected", [(30, fr.LIVE), (200, fr.RECENT), (900, fr.STALE)])
def test_observation_freshness(age_min, expected):
    t = (NOW - dt.timedelta(minutes=age_min)).isoformat()
    assert fr.observation_status({"observed_at_utc": t}, now=NOW)["status"] == expected


def test_missing_observation_is_unavailable_with_reason():
    s = fr.observation_status(None, "TimeoutError: timed out")
    assert s["status"] == fr.UNAVAILABLE and "Timeout" in s["reasons"][0]


def test_live_fetch_failure_is_reported_not_hidden(monkeypatch):
    def boom(*a, **k):
        raise urllib.error.URLError("simulated outage")

    monkeypatch.setattr(w, "_get_json", boom)
    monkeypatch.setattr(w, "_get_text", boom)
    lw = w.LiveWeather(34.04897, 74.39212, 2650.0)
    series, err = lw.series()
    assert series is None and "outage" in err
    assert lw.observation() is None and lw.observation_error()


def test_invalid_open_meteo_payload_is_an_error(monkeypatch):
    monkeypatch.setattr(w, "_get_json", lambda *a, **k: {"hourly": {}})
    series, err = w.LiveWeather(34.0, 74.4, 2650.0).series()
    assert series is None and "no hourly" in err


def test_forecast_public_exposes_freshness_and_flags_old_snapshot(engine):
    f = engine.forecast_public()
    assert f["available"] and f["source"] == "snapshot"
    st = f["data_status"]["forecast"]
    assert st["status"] in fr.STATUSES
    # The bundled snapshot was fetched 2026-12-16: by any later day it is STALE
    # and is_stale must say so (it used to be copied as False from the file).
    if st["status"] == fr.STALE:
        assert f["is_stale"] is True
    assert f["data_status"]["road_closures"]["status"] == fr.SIMULATED
    assert f["data_status"]["traffic"]["status"] == fr.UNAVAILABLE


def test_snow_level_below_freezing_level(engine):
    f = engine.forecast_public()
    if f.get("freezing_level_m") is not None:
        assert f["snow_level_m"] == f["freezing_level_m"] - 300


def test_daily_weather_never_defaults_to_clear_sky(engine):
    f = engine.forecast_public()
    for d in f["daily"]:
        assert d["weather"]  # 'Unknown' when the midday code is missing


@pytest.mark.live
def test_live_open_meteo_reachable_and_sane():
    lw = w.LiveWeather(34.04897, 74.39212, 2650.0)
    series, err = lw.series()
    if series is None:
        pytest.skip(f"BLOCKED: Open-Meteo unreachable ({err})")
    v = series["variables"]
    n = len(series["times"])
    assert n >= 24 * 7
    temps = [x for x in v["temperature_2m"] if x is not None]
    assert temps and all(-45 < t < 35 for t in temps)
    assert all(x is None or x >= 0 for x in v["snowfall"])
    assert series["units"].get("temperature_2m") in ("°C", "\u00b0C")


@pytest.mark.live
def test_live_metar_reachable_and_sane():
    lw = w.LiveWeather(34.04897, 74.39212, 2650.0)
    obs = lw.observation()
    if obs is None:
        pytest.skip(f"BLOCKED: METAR unreachable ({lw.observation_error()})")
    assert obs["icao"] == "VISR"
    assert obs["temperature_c"] is None or -35 < float(obs["temperature_c"]) < 45
    assert 30 < obs["distance_km"] < 40
