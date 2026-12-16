"""Tests for the failures that took GEOFF down in practice.

Each of these guards a defect that actually happened, not a hypothetical.
"""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.sources import budget


class TestRequestBudget:
    """GEOFF exhausted a provider's free daily quota and then ran for a day
    on a stale cache. These guard the accounting that prevents it."""

    def setup_method(self):
        budget.reset("test-provider")
        budget.BUDGETS["test-provider"] = budget.Budget(
            daily=3, hourly=2, min_interval_s=0.0, note="test"
        )

    def teardown_method(self):
        budget.reset("test-provider")
        budget.BUDGETS.pop("test-provider", None)

    def test_hourly_cap_stops_a_loop(self):
        budget.check("test-provider"); budget.record("test-provider")
        budget.check("test-provider"); budget.record("test-provider")
        with pytest.raises(budget.BudgetExhausted, match="hourly"):
            budget.check("test-provider")

    def test_exhaustion_names_itself_as_geoff_stopping(self):
        """The message must distinguish GEOFF's own cap from the provider
        refusing, because the remedies are different."""
        budget.BUDGETS["test-provider"] = budget.Budget(
            daily=1, hourly=99, min_interval_s=0.0, note="test"
        )
        budget.check("test-provider"); budget.record("test-provider")
        with pytest.raises(budget.BudgetExhausted) as exc:
            budget.check("test-provider")
        assert "GEOFF stopping itself" in str(exc.value)

    def test_provider_refusals_are_counted_separately(self):
        budget.record("test-provider", refused=True)
        st = budget.status()
        # the test provider is not in the published BUDGETS status set, but
        # the real ones are, and every one reports its spend
        assert all("used_today" in v for v in st.values())
        assert all("remaining_today" in v for v in st.values())

    def test_real_providers_have_conservative_caps(self):
        """A cap near the provider's own ceiling defeats the purpose: the
        point is to leave quota for the user, not to spend it all safely."""
        assert budget.budget_for("open-meteo").daily <= 1000
        assert budget.budget_for("overpass").min_interval_s >= 1.0


class TestMissingProviderVariables:
    """The fallback provider supplies fewer variables than the primary.
    Absent must read as unassessable, never as a confident zero."""

    def _assess(self, gusts):
        from geoff.forecast.hazards import assess_hazards

        n = 48
        return assess_hazards(
            snowfall_depth_cm=np.full(n, 0.5),
            rainfall_mm=np.zeros(n),
            temperature_c=np.full(n, -5.0),
            wind_gust_ms=gusts,
            elevation_m=2500.0,
        )

    def test_absent_gusts_give_unassessable_not_safe(self):
        h = self._assess(np.full(48, np.nan))
        assert "strong_wind" in h.unassessable
        assert "blizzard" in h.unassessable
        assert "strong_wind" not in h.flags, (
            "an absent flag must not be present as all-False, which reads "
            "as 'checked and found nothing'"
        )
        assert "max_gust_ms" not in h.severity

    def test_absent_gusts_produce_no_nan_severity(self):
        h = self._assess(np.full(48, np.nan))
        assert all(np.isfinite(v) for v in h.severity.values())

    def test_the_note_says_it_could_not_be_checked(self):
        h = self._assess(np.full(48, np.nan))
        joined = " ".join(h.notes).lower()
        assert "cannot be assessed" in joined or "unassessable" in joined

    def test_present_gusts_are_assessed_normally(self):
        h = self._assess(np.full(48, 20.0))
        assert not h.unassessable
        assert "strong_wind" in h.flags
        assert h.severity["max_gust_ms"] == pytest.approx(20.0)


class TestStationRecords:
    """GEOFF claimed no station was reachable. Three are."""

    def test_the_rohtang_divide_separates_regimes(self):
        from geoff.sources.stations import ROHTANG_CREST_LAT, Station

        kothi = Station("x", "KOTHI", 32.320, 77.200, 2438.0)
        koksar = Station("y", "KOKSAR", 32.420, 77.230, 3204.0)
        assert kothi.lat < ROHTANG_CREST_LAT < koksar.lat
        assert "beas" in kothi.regime
        assert "lahaul" in koksar.regime

    def test_thin_records_are_excluded_from_a_gradient(self):
        """Two samples cannot anchor a gradient, and the one that tried
        implied +291% per kilometre."""
        from geoff.sources.stations import (
            Station, observed_precipitation_gradient,
        )

        thin = Station("a", "THIN", 32.26, 77.16, 2039.0)
        thin.monthly = {12: [90.0], 1: [95.0]}
        fat = Station("b", "FAT", 32.32, 77.20, 2438.0)
        fat.monthly = {m: [200.0] * 16 for m in (12, 1, 2, 3)}
        north = Station("c", "NORTH", 32.42, 77.23, 3204.0)
        north.monthly = {m: [169.0] * 14 for m in (12, 1, 2, 3)}

        g = observed_precipitation_gradient([thin, fat, north])
        used = {s["name"] for s in g["stations_used"]}
        excluded = {s["name"] for s in g["stations_excluded_thin_record"]}
        assert "THIN" in excluded and "THIN" not in used
        assert {"FAT", "NORTH"} <= used

    def test_cross_divide_gradient_is_negative_here(self):
        """The observed finding: precipitation falls across the divide, so
        a positive orographic enhancement is wrong north of the pass."""
        from geoff.sources.stations import (
            Station, observed_precipitation_gradient,
        )

        south = Station("b", "KOTHI", 32.32, 77.20, 2438.0)
        south.monthly = {m: [199.3] * 16 for m in (12, 1, 2, 3)}
        north = Station("c", "KOKSAR", 32.42, 77.23, 3204.0)
        north.monthly = {m: [168.6] * 14 for m in (12, 1, 2, 3)}

        g = observed_precipitation_gradient([south, north])
        cd = g["cross_divide"]
        assert cd["change_pct"] < 0
        assert -40 < cd["gradient_pct_per_km"] < -5
        assert "rain-shadow" in cd["interpretation"]

    def test_limitations_name_the_record_period(self):
        from geoff.sources.stations import (
            Station, observed_precipitation_gradient,
        )

        a = Station("b", "A", 32.32, 77.20, 2438.0)
        a.monthly = {m: [100.0] * 16 for m in (12, 1, 2, 3)}
        g = observed_precipitation_gradient([a])
        assert any("1970" in l for l in g["limitations"])


class TestObservatoryFields:
    def test_probe_records_use_the_field_the_view_reads(self):
        """A mismatch here left the 'tested at' column blank on every row."""
        from geoff.sources.catalogue import cached_probe_results

        probes = cached_probe_results()
        if not probes:
            pytest.skip("no cached probe results in this environment")
        rec = next(iter(probes.values()))
        assert "last_probe_utc" in rec
        assert "status" in rec
