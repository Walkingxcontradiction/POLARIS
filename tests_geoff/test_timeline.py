"""Tests for the road-closure timeline built from hourly snowfall."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.impact.timeline import (
    CLASS_LABELS, closure_timeline, rolling_load_cm, timeline_rows_for_display,
)


class TestRollingLoad:
    def test_window_two_on_a_short_series(self):
        assert rolling_load_cm([1, 2, 3, 4], window_h=2) == pytest.approx(
            [1, 3, 5, 7]
        )

    def test_first_hours_sum_from_the_start(self):
        """No NaNs at the front: the road starts with whatever has fallen."""
        out = rolling_load_cm([1, 1, 1, 1], window_h=24)
        assert out == pytest.approx([1, 2, 3, 4])

    def test_constant_rate_reaches_the_window_total(self):
        out = rolling_load_cm(np.full(48, 2.0), window_h=24)
        assert out[0] == pytest.approx(2.0)
        assert out[23] == pytest.approx(48.0)
        assert out[-1] == pytest.approx(48.0)
        assert out.shape == (48,)

    def test_window_beyond_the_series_is_the_running_total(self):
        out = rolling_load_cm([0.5, 0.5, 0.5], window_h=72)
        assert out == pytest.approx([0.5, 1.0, 1.5])

    def test_nan_and_empty_inputs(self):
        assert rolling_load_cm([], 24).size == 0
        out = rolling_load_cm([1.0, np.nan, 1.0], 24)
        assert np.isfinite(out).all()
        assert out[-1] == pytest.approx(2.0)

    def test_never_larger_than_the_window_total(self):
        rng = np.random.default_rng(0)
        x = rng.uniform(0, 5, size=200)
        out = rolling_load_cm(x, window_h=24)
        assert out.max() <= x.max() * 24 + 1e-9
        assert (np.diff(out) <= x[1:] + 1e-9).all()


class TestClosureTimeline:
    def test_steady_two_cm_per_hour_closes_classes_at_threshold_over_two(self):
        tl = closure_timeline(np.full(48, 2.0))
        by = {r["road_class"]: r for r in tl["rows"]}
        track = by["track"]          # 10 cm
        residential = by["residential"]  # 15 cm
        trunk = by["trunk"]          # 40 cm
        assert track["first_hour"] == 5      # 5 h * 2 cm = 10
        assert residential["first_hour"] == 8  # ceil(15 / 2) = 8 -> 16 cm
        assert trunk["first_hour"] == 20     # 20 h * 2 cm = 40
        assert track["hours_closed"] == 48 - 5 + 1
        assert trunk["hours_closed"] == 48 - 20 + 1
        assert tl["n_classes_closed"] == len(tl["rows"])

    def test_lower_threshold_closes_first(self):
        tl = closure_timeline(np.full(72, 1.5))
        closing = [r for r in tl["rows"] if r["closes"]]
        assert closing
        assert tl["first_closure"]["threshold_cm"] == min(
            r["threshold_cm"] for r in closing
        )

    def test_quiet_forecast_closes_nothing(self):
        tl = closure_timeline(np.zeros(72))
        assert tl["n_classes_closed"] == 0
        assert tl["first_closure"] is None
        assert all(r["first_hour"] is None for r in tl["rows"])
        assert tl["peak_load_cm"] == 0.0

    def test_first_time_is_read_from_the_time_axis(self):
        times = [f"2026-01-01T{h:02d}:00" for h in range(48)]
        tl = closure_timeline(np.full(48, 2.0), times=times)
        trunk = tl["trunk"]
        assert trunk["first_time"] == times[trunk["first_hour"] - 1]

    def test_timing_matters_not_just_the_total(self):
        """The same 60 cm, spread evenly or dumped in a day, closes the trunk
        very differently: 3 cm/h reaches 40 cm in a day; 24 h of nothing
        followed by a dump is different again."""
        steady = closure_timeline(np.full(48, 60.0 / 48))
        burst = closure_timeline(np.concatenate([np.zeros(24), np.full(24, 2.5)]))
        assert steady["trunk"]["closes"] is False or steady["trunk"]["first_hour"] > 24
        assert burst["trunk"]["closes"] is True
        # burst: 20 h into the second day at 2.5 cm/h reaches 40 cm (hour 40)
        assert burst["trunk"]["first_hour"] == 40

    def test_custom_thresholds_are_honoured(self):
        tl = closure_timeline(np.full(30, 1.0), thresholds={"trunk": 12.0})
        assert len(tl["rows"]) == 1
        assert tl["rows"][0]["first_hour"] == 12
        assert tl["trunk"]["closes"] is True

    def test_empty_series_is_handled(self):
        tl = closure_timeline([])
        assert tl["load_cm"].size == 0
        assert tl["n_classes_closed"] == 0
        assert tl["trunk"]["closes"] is False

    def test_every_configured_class_has_a_readable_label(self):
        tl = closure_timeline(np.zeros(24))
        assert {r["road_class"] for r in tl["rows"]} == set(
            gcfg.ROAD_CLOSURE_SNOW_CM
        )
        for r in tl["rows"]:
            assert r["label"] == CLASS_LABELS[r["road_class"]]
            assert r["label"]


class TestDisplayRows:
    def test_key_roads_come_first_and_quiet_classes_say_so(self):
        tl = closure_timeline(np.zeros(24))
        rows = timeline_rows_for_display(tl)
        assert rows[0]["road class"] == "trunk route"
        assert all(r["first crossed"] == "not in this window" for r in rows)
        assert len(rows) == len(gcfg.ROAD_CLOSURE_SNOW_CM)
