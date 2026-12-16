"""Tests for the Storm Lab risk assessment drawn on the Digital Twin."""
from __future__ import annotations

import json

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.impact.network import (
    RoadCondition, build_road_network, mark_routable_core,
)
from geoff.scenarios.lab import LabParams
from geoff.scenarios.risk import (
    ON_FOOT_BAND_MIN, RISK_BANDS, ROAD_CLOSED_COLOR, _band_for_row,
    assess_storm_risk, road_class_threshold_cm, road_status,
)
from tests_geoff.test_network import _Bundle, _Feat
from tests_geoff.test_storm_lab import _series


class _Terrain:
    def __init__(self, elevation):
        self.elevation = elevation


class _Layers:
    def __init__(self, roads):
        self.roads = roads
        self.points = []
        self.rivelines = []
        self.rivers = []
        self.counts = {}
        self.disclosures = []
        self.attribution = "test layers"


def _pt(lon, lat, kind, name):
    return {"position": [lon, lat, 2000.0], "kind": kind, "name": name,
            "osm_id": name, "elevation_m": 2000.0, "population": None}


def _context(*, residential_only=False, n_hours=24, wet=0.5,
             settlements_at=(0.01, 0.02, 0.03, 0.04, 0.05)):
    """A tiny but real terrain/network context: five settlements along a
    road with a hospital at one end, and a short residential side road."""
    yy, xx = np.mgrid[0:80, 0:80]
    elev = (1950.0 + 26.0 * xx + 60.0 * np.sin(yy / 5.0)).astype(float)
    h = _pt(77.0, 32.2, "hospital", "H")
    setts = [_pt(77.0 + d, 32.2, "settlement", f"s{i}")
             for i, d in enumerate(settlements_at, start=1)]
    primary = _Feat("w1", "residential" if residential_only else "primary",
                    [(77.0 + 0.01 * i, 32.2) for i in range(6)])
    side = _Feat("w2", "residential",
                 [(77.0, 32.2), (77.0, 32.205), (77.0, 32.21)])
    net = build_road_network(_Bundle([primary, side]))
    mark_routable_core(net, [h])
    main_cls = "residential" if residential_only else "primary"
    layers = _Layers([
        {"osm_id": "w1", "road_class": main_cls, "tier": "primary",
         "is_bridge": False},
        {"osm_id": "w1", "road_class": main_cls, "tier": "primary",
         "is_bridge": True},
        {"osm_id": "w2", "road_class": "residential", "tier": "local",
         "is_bridge": False},
    ])
    return {"series": _series(n_hours=n_hours, cold=-2.0, wet=wet),
            "terrain": _Terrain(elev), "network": net, "settlements": setts,
            "facilities": [h], "layers": layers, "area": None}


@pytest.fixture(scope="module")
def ctx():
    # 24 h at 0.5 mm/h: x0.3 gives ~3 cm at the valley (no class shuts),
    # x1.0 gives ~11 cm (no class shuts), x2.0 gives ~21 cm (residential
    # shuts at 15 cm while primary stays open under 35 cm).
    return _context()


def _row(t, te):
    return {"ttes_min": t, "ttes_effective_min": te}


class TestBands:
    def test_road_route_is_banded_at_the_critical_threshold(self):
        assert _band_for_row(_row(20.0, 20.0)) == "car_under_1h"
        assert _band_for_row(_row(gcfg.TTES_CRITICAL_MIN, 20.0)) == "car_under_1h"
        assert _band_for_row(_row(gcfg.TTES_CRITICAL_MIN + 0.1, 20.0)) == "car_over_1h"

    def test_no_vehicle_route_falls_to_the_on_foot_band(self):
        assert _band_for_row(_row(float("inf"), 60.0)) == "on_foot_under_2h"
        assert _band_for_row(_row(float("inf"), ON_FOOT_BAND_MIN)) == "on_foot_under_2h"
        assert _band_for_row(_row(float("inf"), ON_FOOT_BAND_MIN + 1.0)) == "on_foot_over_2h"

    def test_unreachable_even_on_foot_is_its_own_band(self):
        assert _band_for_row(_row(float("inf"), float("inf"))) == "not_connected"

    def test_band_table_is_drawable_and_ordered(self):
        assert list(RISK_BANDS) == [
            "car_under_1h", "car_over_1h", "on_foot_under_2h",
            "on_foot_over_2h", "not_connected",
        ]
        for key, b in RISK_BANDS.items():
            assert len(b["color"]) == 3 and all(0 <= c <= 255 for c in b["color"]), key
            assert b["label"] and b["short"], key
        colours = [tuple(b["color"]) for b in RISK_BANDS.values()]
        assert len(set(colours)) == len(colours)
        assert tuple(ROAD_CLOSED_COLOR) not in colours


class TestRoadStatus:
    def test_link_classes_follow_their_parent_threshold(self):
        assert road_class_threshold_cm("trunk_link") == \
            gcfg.ROAD_CLOSURE_SNOW_CM["trunk"]
        assert road_class_threshold_cm("living_street") == \
            gcfg.ROAD_CLOSURE_SNOW_CM["residential"]
        assert road_class_threshold_cm("primary_link") == \
            gcfg.ROAD_CLOSURE_SNOW_CM["primary"]

    def test_unknown_class_never_closes(self):
        st = road_status(RoadCondition.from_snow(500.0), "weird")
        assert not st["closed"] and st["threshold_cm"] is None
        assert st["factor"] == 1.0

    def test_open_road_reports_its_speed_factor(self):
        st = road_status(RoadCondition.from_snow(12.0), "residential")
        assert not st["closed"]
        assert st["closure_class"] == "residential"
        assert "30%" in st["status"]

    def test_closed_road_reports_zero_factor_and_the_threshold(self):
        thr = gcfg.ROAD_CLOSURE_SNOW_CM["primary"]
        st = road_status(RoadCondition.from_snow(thr + 1.0), "primary_link")
        assert st["closed"]
        assert st["closure_class"] == "primary"
        assert st["threshold_cm"] == thr
        assert st["factor"] == 0.0
        assert "closed" in st["status"]
        # one centimetre short of the threshold is still open
        assert not road_status(RoadCondition.from_snow(thr - 1.0), "primary_link")["closed"]

    def test_clear_weather_reads_as_open_at_full_speed(self):
        st = road_status(RoadCondition.clear(), "primary")
        assert st["status"] == "open at clear-weather speed"


class TestAssessment:
    def test_quiet_setting_closes_nothing(self, ctx):
        r = assess_storm_risk(ctx, LabParams(precip_multiplier=0.3))
        assert r is not None
        assert r.valley_peak24_cm < gcfg.ROAD_CLOSURE_SNOW_CM["track"]
        assert r.stats["closed_classes"] == []
        assert r.stats["n_roads_closed"] == 0
        assert r.stats["n_lost_vehicle_access"] == 0
        assert r.bands["car_under_1h"] == 5
        assert all(not v["closed"] for v in r.road_verdicts.values())
        assert any("no road class" in f.lower() for f in r.findings)

    def test_heavier_setting_shuts_local_roads_before_the_trunk(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0))
        assert r.stats["closed_classes"] == ["residential"]
        assert r.stats["open_classes"] == ["primary"]
        # two of the three drawn road pieces: the residential side road plus
        # the bridge piece is primary, so only w2 is closed
        assert r.stats["n_roads"] == 3 and r.stats["n_roads_closed"] == 1
        assert r.road_verdicts["w2"]["closed"] is True
        assert r.road_verdicts["w1"]["closed"] is False
        assert r.road_verdicts["w1"]["threshold_cm"] == \
            gcfg.ROAD_CLOSURE_SNOW_CM["primary"]

    def test_more_precipitation_never_means_fewer_closed_road_classes(self, ctx):
        from geoff.scenarios.lab import LabParams

        counts = []
        for m in (0.3, 1.0, 2.0, 3.0):
            r = assess_storm_risk(ctx, LabParams(precip_multiplier=m))
            counts.append((r.valley_peak24_cm, len(r.stats["closed_classes"])))
        peaks = [c[0] for c in counts]
        closed = [c[1] for c in counts]
        assert peaks == sorted(peaks)
        assert closed == sorted(closed)

    def test_findings_name_every_shut_class_once(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0))
        line = next(f for f in r.findings if "road classes drawn here are shut" in f)
        assert "1 of 2" in line
        assert "residential (closes at 15 cm)" in line

    def test_missing_inputs_are_refused_not_guessed(self, ctx):
        from geoff.scenarios.lab import LabParams

        broken = dict(ctx)
        broken["terrain"] = None
        assert assess_storm_risk(broken, LabParams()) is None
        assert assess_storm_risk({}, LabParams()) is None

    def test_payload_is_json_and_keyed_for_the_browser(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=0.3))
        payload = r.to_payload()
        text = json.dumps(payload)
        back = json.loads(text)
        assert set(payload) >= {
            "title", "description", "valley_peak24_cm", "valley_total_cm",
            "condition", "headline", "bands", "road_verdicts",
            "settlement_risk", "road_closed_color", "legend",
        }
        assert "HYPOTHETICAL" in payload["title"]
        assert payload["road_closed_color"] == ROAD_CLOSED_COLOR
        assert set(payload["road_verdicts"]) == {"w1", "w2"}
        assert set(payload["settlement_risk"]) == {"s1", "s2", "s3", "s4", "s5"}
        for name, s in back["settlement_risk"].items():
            assert s["band"] in RISK_BANDS, name
            assert s["color"] == RISK_BANDS[s["band"]]["color"], name
            assert s["status"] == RISK_BANDS[s["band"]]["short"], name
        assert sum(back["bands"].values()) == len(back["settlement_risk"])
        # legend: every band plus the closed-road colour, nothing else
        assert len(payload["legend"]) == len(RISK_BANDS) + 1
        assert payload["legend"][-1]["color"] == ROAD_CLOSED_COLOR
        assert payload["headline"] == r.headline()
        assert "no road class shuts" in payload["headline"]
        assert "vehicle access lost" in payload["headline"]
        loud = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0)).to_payload()
        assert "road class(es) shut" in loud["headline"]

    def test_fields_are_on_the_terrain_grid(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0))
        assert r.snow_field_total.shape == ctx["terrain"].elevation.shape
        assert r.snow_field_24h.shape == ctx["terrain"].elevation.shape
        assert r.avalanche_index.shape == ctx["terrain"].elevation.shape
        # the 24 h field is never deeper than the total, and the total field
        # is bounded by the valley band and the top band
        # the 24 h peak is never deeper than the total, cell by cell, and the
        # valley-band value sits inside each field's range
        assert np.all(r.snow_field_24h <= r.snow_field_total + 1e-6)
        assert np.nanmin(r.snow_field_24h) <= r.valley_peak24_cm <= \
            np.nanmax(r.snow_field_24h) + 1e-6
        assert np.nanmin(r.snow_field_total) <= r.valley_total_cm <= \
            np.nanmax(r.snow_field_total) + 1e-6

    def test_avalanche_index_is_documented_as_saturating(self, ctx):
        """The snow-load term stops at 30 cm, so above that the index is
        identical between storms. That is a limitation, and the caveats have
        to say so rather than let the tint read as storm-specific."""
        from geoff.scenarios.lab import LabParams

        wet = _context(n_hours=24, wet=1.0)
        a = assess_storm_risk(wet, LabParams(precip_multiplier=2.5))
        b = assess_storm_risk(wet, LabParams(precip_multiplier=3.0))
        assert a.valley_peak24_cm > 30.0 and b.valley_peak24_cm > a.valley_peak24_cm
        assert np.nanmin(a.snow_field_24h) >= 30.0
        np.testing.assert_allclose(a.avalanche_index, b.avalanche_index)
        text = " ".join(a.caveats).lower()
        assert "30 cm" in text
        assert "triage" in text
        assert "not an avalanche forecast" in text

    def test_caveats_state_what_the_assessment_is_not(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0))
        text = " ".join(r.caveats).lower()
        assert "not a storm simulation" in text
        assert "class-uniform" in text
        assert "boundary artefact" in text or "study network" in text
        assert "planning" in text
        assert r.description == LabParams(precip_multiplier=2.0).describe()

    def test_saturation_is_flagged_when_every_route_shuts(self):
        """When the only road class shuts, vehicle access fails for everyone
        at once. That is a property of the class-uniform thresholds and the
        assessment must carry the saturation note, not present it as a
        ranking of settlements."""
        from geoff.scenarios.lab import LabParams

        c = _context(residential_only=True)
        quiet = assess_storm_risk(c, LabParams(precip_multiplier=0.3))
        assert not quiet.stats["saturated"]
        assert quiet.stats["n_lost_vehicle_access"] == 0

        loud = assess_storm_risk(c, LabParams(precip_multiplier=2.0))
        assert loud.stats["closed_classes"] == ["residential"]
        assert loud.stats["n_lost_vehicle_access"] == 5
        assert loud.stats["saturated"] is True
        assert any("closure model shuts a whole road class" in cv for cv in loud.caveats)
        assert loud.stats["n_by_road"] == 0
        assert loud.bands["car_under_1h"] + loud.bands["car_over_1h"] == 0

    def test_summary_names_the_numbers_the_page_shows(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0))
        s = r.summary()
        assert s["bands"] == r.bands
        assert s["n_roads"] == len(r.road_verdicts) == 2
        assert s["n_roads_closed"] == r.stats["n_roads_closed"]
        assert s["avalanche"]["mean_index"] >= 0.0
        json.dumps(s)


class TestTwinHtmlCarriesTheScenario:
    """The browser component only looks verdicts up; the verdicts and every
    colour and label must arrive in the embedded payload."""

    class _Tex:
        attribution = "test terrain"
        elevation_decoder = {"rScaler": 1.0, "gScaler": 0.0, "bScaler": 0.0,
                             "offset": 0.0}
        elevation_range = (1400.0, 6000.0)
        overlays_applied = ["hypsometric tint (absolute elevation)"]

        def bounds_for_deck(self):
            return [77.0, 32.1, 77.4, 32.4]

        def elevation_data_url(self):
            return "data:image/png;base64,AAAA"

        def surface_data_url(self):
            return "data:image/png;base64,BBBB"

    def _html(self, risk=None):
        from geoff_ui.deck3d import build_twin_html

        return build_twin_html(
            self._Tex(), _Layers([{"osm_id": "w1", "road_class": "primary",
                                   "tier": "primary", "is_bridge": False,
                                   "path": [[77.0, 32.2, 2000.0], [77.1, 32.3, 2100.0]],
                                   "color": [255, 204, 120], "width": 22}]),
            height=300, risk=risk,
        )

    def test_payload_has_no_risk_in_forecast_mode(self):
        html = self._html(None)
        assert '"risk": null' in html
        assert 'id="riskbar"' in html        # present in the DOM but hidden
        assert "const RISK = DATA.risk || null;" in html

    def test_payload_carries_the_scenario_verdicts(self, ctx):
        from geoff.scenarios.lab import LabParams

        r = assess_storm_risk(ctx, LabParams(precip_multiplier=2.0))
        html = self._html(r.to_payload())
        assert json.dumps(r.to_payload()).replace("</", "<\\/")[:400] in html
        for needle in ("settlementRisk", "roadVerdict", "road_closed_color",
                       "STORM LAB SCENARIO"):
            assert needle in html, needle
