"""Tests for the Storm Lab: parameters, event detection, surrogate model."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.scenarios.lab import (
    DETECTION_RULES, FEATURES, PARAM_SPECS, TARGETS, LabParams, ceiling,
    detect_event, series_fingerprint,
)
from geoff.scenarios.storm import StormScenario, _modified_series
from geoff.sources.weather import WeatherSeries


def _series(n_hours: int = 168, cold: float = -2.0, wet: float = 2.0):
    """A synthetic forecast with a diurnal-less, cold, wet profile."""
    times = [f"2026-01-{1 + i // 24:02d}T{i % 24:02d}:00" for i in range(n_hours)]
    t = np.full(n_hours, cold, dtype=float)
    return WeatherSeries(
        lon=77.19, lat=32.24, requested_elevation_m=2000.0,
        model_elevation_m=2000.0, times=times,
        variables={
            "temperature_2m": t,
            "dew_point_2m": t - 2.0,
            "relative_humidity_2m": np.full(n_hours, 85.0),
            "precipitation": np.full(n_hours, wet),
            "rain": np.zeros(n_hours),
            "showers": np.zeros(n_hours),
            "snowfall": np.full(n_hours, wet * 0.7),
            "pressure_msl": np.full(n_hours, 800.0),
            "surface_pressure": np.full(n_hours, 800.0),
            "freezing_level_height": np.full(n_hours, 1200.0),
            "wind_gusts_10m": np.full(n_hours, 12.0),
            "cloud_cover": np.full(n_hours, 90.0),
        },
        label="TEST SERIES",
    )


class TestLabParams:
    def test_vector_roundtrip(self):
        p = LabParams(precip_multiplier=1.5, temperature_offset_c=-3.0,
                      humidity_offset_pct=4.0, duration_multiplier=0.75,
                      orographic_gradient_pct_per_km=25.0)
        q = LabParams.from_vector(p.as_vector())
        assert q == p

    def test_every_feature_has_a_spec(self):
        assert tuple(PARAM_SPECS) == FEATURES
        for k, spec in PARAM_SPECS.items():
            assert spec["min"] <= spec["default"] <= spec["max"], k

    def test_baseline_detection(self):
        assert LabParams().is_baseline()
        assert not LabParams(precip_multiplier=2.0).is_baseline()

    def test_temperature_describe_uses_the_degree_symbol(self):
        d = LabParams(temperature_offset_c=-3.5).describe()
        assert len(d) == 1 and d[0] == "3.5 °C colder than forecast"
        d = LabParams(temperature_offset_c=2.0).describe()
        assert d[0] == "2.0 °C warmer than forecast"

    def test_every_slider_states_its_unit_and_sign(self):
        """A bare slider number is ambiguous: is 3 warmer or colder, is 2
        twice or half? Each control carries a labelled slider, a unit and a
        display format whose sign and suffix say which way it moves."""
        for k, spec in PARAM_SPECS.items():
            for field in ("slider_label", "unit", "format", "help"):
                assert spec.get(field), f"{k} has no {field}"
            assert spec["format"] not in (None, ""), k
        # signed shifts carry an explicit +/- and the unit
        assert PARAM_SPECS["temperature_offset_c"]["format"] == "%+.1f °C"
        assert PARAM_SPECS["humidity_offset_pct"]["format"] == "%+.0f %%"
        # multipliers carry the multiplication sign, never a bare decimal
        assert PARAM_SPECS["precip_multiplier"]["format"].startswith("×")
        assert PARAM_SPECS["duration_multiplier"]["format"].startswith("×")
        assert PARAM_SPECS["orographic_gradient_pct_per_km"]["format"].endswith("%%/km")
        # the help text spells out a positive and a negative example
        temp_help = PARAM_SPECS["temperature_offset_c"]["help"]
        assert "+3.0 °C" in temp_help and "−7.0 °C" in temp_help
        assert "colder" in temp_help and "warmer" in temp_help
        assert "×1.00" in PARAM_SPECS["precip_multiplier"]["help"]
        assert "×2.00" in PARAM_SPECS["precip_multiplier"]["help"]

    def test_describe_mentions_only_moved_controls(self):
        d = LabParams(precip_multiplier=2.0).describe()
        assert len(d) == 1 and "100% more" in d[0]
        assert LabParams().describe() == ["exactly the forecast as issued"]

    def test_to_scenario_carries_every_control(self):
        p = LabParams(precip_multiplier=1.6, temperature_offset_c=4.0,
                      humidity_offset_pct=8.0, duration_multiplier=0.75,
                      orographic_gradient_pct_per_km=40.0)
        sc = p.to_scenario()
        assert isinstance(sc, StormScenario)
        assert sc.precip_multiplier == 1.6
        assert sc.temperature_offset_c == 4.0
        assert sc.humidity_offset_pct == 8.0
        assert sc.duration_multiplier == 0.75
        assert sc.orographic_gradient_pct_per_km == 40.0


class TestDuration:
    def test_duration_multiplier_truncates_the_window(self):
        """It was declared on StormScenario but never applied."""
        s = _series(96)
        short = _modified_series(
            s, StormScenario(name="short", duration_multiplier=0.5)
        )
        assert len(short.times) == 48
        for arr in short.variables.values():
            assert arr.shape[0] == 48
        # the original is untouched: _modified_series works on a copy
        assert len(s.times) == 96

    def test_duration_one_leaves_the_window_alone(self):
        s = _series(72)
        same = _modified_series(s, StormScenario(name="same"))
        assert len(same.times) == 72


class TestDetectEvent:
    def test_cold_wet_series_is_a_snowstorm(self):
        d = detect_event(LabParams(), _series(cold=-4.0, wet=3.0))
        assert d["kind"] == "snowstorm"
        assert d["hazards"]

    def test_warm_wet_series_is_rain(self):
        d = detect_event(LabParams(temperature_offset_c=6.0),
                         _series(cold=2.0, wet=1.5))
        assert d["kind"] in ("rain", "rain-on-snow", "mixed: heavy rain, then snow")

    def test_dry_series_is_quiet(self):
        d = detect_event(LabParams(), _series(cold=-2.0, wet=0.0))
        assert d["kind"] == "quiet"
        assert not d["hazards"]

    def test_more_precipitation_does_not_reduce_valley_snow(self):
        s = _series(cold=-4.0, wet=1.5)
        a = detect_event(LabParams(precip_multiplier=1.0), s)["stats"]
        b = detect_event(LabParams(precip_multiplier=2.0), s)["stats"]
        assert b["valley_snow_cm"] >= a["valley_snow_cm"]

    def test_warmer_offset_moves_precipitation_to_rain(self):
        s = _series(cold=0.0, wet=2.0)
        cold = detect_event(LabParams(temperature_offset_c=-4.0), s)["stats"]
        warm = detect_event(LabParams(temperature_offset_c=4.0), s)["stats"]
        assert warm["valley_rain_mm"] > cold["valley_rain_mm"]

    def test_basis_and_rules_are_exposed(self):
        d = detect_event(LabParams(), _series())
        assert d["basis"]
        assert d["rules"] == DETECTION_RULES
        assert d["confidence"] in ("high", "moderate")

    def test_detect_is_fast(self):
        """The detector is a threshold table on cheap inputs: no graph work."""
        import time

        s = _series()
        t0 = time.time()
        for _ in range(5):
            detect_event(LabParams(precip_multiplier=1.4), s)
        assert (time.time() - t0) / 5 < 0.5


class TestFingerprint:
    def test_same_series_same_fingerprint(self):
        assert series_fingerprint(_series()) == series_fingerprint(_series())

    def test_changed_forecast_changes_fingerprint(self):
        a = _series(wet=2.0)
        b = _series(wet=2.5)
        assert series_fingerprint(a) != series_fingerprint(b)


class TestCeiling:
    def test_quiet_setting_has_no_ceiling(self):
        assert ceiling({"loading_snow_cm": 5.0}) is None

    def test_above_trunk_closure_reports_ceiling(self):
        trunk = float(gcfg.ROAD_CLOSURE_SNOW_CM.get("trunk", 40.0))
        c = ceiling({"loading_snow_cm": trunk + 10.0})
        assert c is not None
        assert c["trunk_closure_cm"] == trunk
        assert "walking pace" in c["text"]


@pytest.fixture(scope="module")
def fitted():
    """The surrogate is fitted on a small grid of real runs, then checked."""
    from geoff.impact.network import build_road_network, mark_routable_core
    from tests_geoff.test_network import _Bundle, _Feat
    from geoff.scenarios.lab import train_surrogate

    h = {"position": [77.03, 32.2], "kind": "hospital", "name": "H",
         "osm_id": "H", "elevation_m": 2000.0, "population": None}
    setts = [{"position": [77.0 + 0.01 * i, 32.2], "kind": "settlement",
              "name": f"s{i}", "osm_id": f"s{i}", "elevation_m": 2000.0,
              "population": None} for i in range(1, 5)]
    way = _Feat("w", "primary", [(77.0 + 0.01 * i, 32.2) for i in range(6)])
    net = build_road_network(_Bundle([way]))
    mark_routable_core(net, [h])
    return train_surrogate(_series(), net, setts, [h], n_samples=12, seed=3)


class TestSurrogate:
    def test_targets_and_metrics_line_up(self, fitted):
        assert set(fitted.targets) == set(TARGETS)
        assert set(fitted.metrics) == set(TARGETS)
        for m in fitted.metrics.values():
            assert "mae" in m and "r2" in m and m["mae"] >= 0

    def test_predictions_are_clipped_to_observed_range(self, fitted):
        wild = LabParams(precip_multiplier=3.0, temperature_offset_c=-8.0)
        pred = fitted.predict(wild)
        for k, (lo, hi) in fitted.bounds.items():
            assert lo - 1e-6 <= pred[k] <= hi + 1e-6, k

    def test_accuracy_summary_is_finite(self, fitted):
        acc = fitted.accuracy()
        assert np.isfinite(acc["mean_r2"])
        assert acc["mae"]


class TestSensitivity:
    """The fitted model queried over the slider box: not a new model, just
    the cheapest useful question to ask a response surface."""

    def test_one_row_per_slider_sorted_by_journey_swing(self, fitted):
        from geoff.scenarios.lab import one_at_a_time

        rows = one_at_a_time(fitted, LabParams(precip_multiplier=1.4))
        assert [r["feature"] for r in rows] and len(rows) == len(FEATURES)
        assert {r["feature"] for r in rows} == set(FEATURES)
        swings = [r["median_effective_min_swing"] for r in rows]
        assert swings == sorted(swings, reverse=True)
        for r in rows:
            assert r["median_effective_min_swing"] == pytest.approx(
                abs(r["median_effective_min_high"] - r["median_effective_min_low"])
            )
            assert r["loading_snow_cm_swing"] >= 0.0
            spec = PARAM_SPECS[r["feature"]]
            assert r["low_value"] == spec["min"]
            assert r["high_value"] == spec["max"]

    def test_response_sweep_spans_the_range_and_matches_predict(self, fitted):
        from geoff.scenarios.lab import response_sweep

        xs, ys = response_sweep(fitted, LabParams(), "precip_multiplier")
        spec = PARAM_SPECS["precip_multiplier"]
        assert len(xs) == 41
        assert xs[0] == pytest.approx(spec["min"])
        assert xs[-1] == pytest.approx(spec["max"])
        # a point that lies exactly on the sweep grid must equal predict()
        # with the same other controls held
        p = LabParams(precip_multiplier=float(xs[10]), temperature_offset_c=-1.5)
        _, ys_at_p = response_sweep(fitted, p, "precip_multiplier")
        assert ys_at_p[10] == pytest.approx(
            fitted.predict(p)["median_effective_min"]
        )

    def test_response_sweep_rejects_an_unknown_slider(self, fitted):
        from geoff.scenarios.lab import response_sweep

        with pytest.raises(KeyError):
            response_sweep(fitted, LabParams(), "rain_mm")


class TestSurrogateStorage:
    def test_saving_a_new_forecast_replaces_the_old_cache(
        self, tmp_path, monkeypatch
    ):
        import geoff_config as gcfg
        from geoff.scenarios.lab import SurrogateModel, save_surrogate

        monkeypatch.setattr(gcfg, "GEOFF_CACHE", tmp_path)
        m1 = SurrogateModel(family="test", fingerprint="old_fp", n_samples=10)
        m2 = SurrogateModel(family="test", fingerprint="new_fp", n_samples=10)
        p1 = save_surrogate(m1, "manali")
        assert p1.exists()
        p2 = save_surrogate(m2, "manali")
        assert p2.exists() and not p1.exists()
        from geoff.scenarios.lab import load_surrogate

        assert load_surrogate("manali", "new_fp") is not None
        assert load_surrogate("manali", "old_fp") is None
