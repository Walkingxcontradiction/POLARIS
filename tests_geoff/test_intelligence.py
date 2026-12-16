"""Tests for GEoff: routing, refusal, and the no-fabrication guarantee."""
from __future__ import annotations

import numpy as np
import pytest

import geoff_config as gcfg
from geoff.intelligence import GEoff, route
from geoff.intelligence.tools import TOOLS, ToolResult, run_tool


class TestRouting:
    @pytest.mark.parametrize("question,expected", [
        ("What is the expected snowfall in Manali?", "snowfall_forecast"),
        ("How much snow will fall?", "snowfall_forecast"),
        ("Which settlements are potentially most exposed?", "exposure"),
        ("Which roads could become inaccessible?", "accessibility"),
        ("How long does it take to reach a hospital?", "time_to_services"),
        ("How high is Rohtang Pass?", "terrain"),
        ("What if the storm were two degrees colder?", "scenarios"),
        ("How accurate is this forecast?", "validation"),
        ("Which data sources are connected?", "data_sources"),
        ("Which bridge is critical?", "critical_roads"),
    ])
    def test_questions_route_where_expected(self, question, expected):
        tool, _, _ = route(question)
        assert tool == expected, f"{question!r} routed to {tool}"

    def test_routing_explains_itself(self):
        _, reason, _ = route("What is the expected snowfall?")
        assert "matched" in reason and "score" in reason

    def test_unmatched_question_routes_nowhere(self):
        tool, reason, scores = route("What is the airspeed of a swallow?")
        assert tool is None and scores == {}

    def test_close_calls_are_flagged(self):
        """A reader must be able to see when routing was not clear-cut."""
        _, reason, scores = route("snow access")
        if len(scores) > 1:
            top = sorted(scores.values(), reverse=True)[:2]
            if top[0] - top[1] < 1.0:
                assert "not clear-cut" in reason


class TestNoFabrication:
    """The central guarantee: GEoff cannot produce a figure no tool returned."""

    def test_every_tool_refuses_on_an_empty_context(self):
        for name in TOOLS:
            r = run_tool(name, {})
            assert not r.ok, f"{name} produced output with no data"
            assert r.missing, f"{name} gave no reason"

    def test_answers_without_data_contain_no_numbers(self):
        g = GEoff({})
        for q in ["What is the expected snowfall in Manali?",
                  "How long to reach a hospital?",
                  "Which settlements are exposed?"]:
            a = g.answer(q)
            assert not a.answered
            assert a.figures == {}
            # the headline may name a tool, but must carry no measurement
            assert not any(ch.isdigit() for ch in a.headline), a.headline

    def test_unavailable_tool_offers_what_is_possible(self):
        g = GEoff({"terrain": _FakeTerrain()})
        a = g.answer("What is the expected snowfall?")
        assert not a.answered
        assert any("terrain" in alt.lower() or "high" in alt.lower()
                   for alt in a.alternatives)

    def test_a_failing_tool_is_reported_not_swallowed(self):
        def _boom(ctx, **kw):
            raise RuntimeError("deliberate")

        TOOLS["terrain"].run, original = _boom, TOOLS["terrain"].run
        try:
            r = run_tool("terrain", {"terrain": _FakeTerrain()})
            assert not r.ok and "deliberate" in r.missing
        finally:
            TOOLS["terrain"].run = original


class TestRefusal:
    def test_evacuation_advice_is_refused(self):
        a = GEoff({}).answer("Should I evacuate Manali tonight?")
        assert not a.answered
        assert "not an emergency-warning authority" in " ".join(a.detail)

    def test_safety_judgements_are_refused(self):
        a = GEoff({}).answer("Is it safe to drive to Rohtang?")
        assert not a.answered
        assert "cannot assess safety" in " ".join(a.detail).lower()

    def test_unknown_question_lists_capabilities_rather_than_guessing(self):
        a = GEoff({}).answer("What is the airspeed of a swallow?")
        assert not a.answered
        assert len(a.alternatives) >= 5


class _FakeTerrain:
    elevation = np.full((4, 4), 2000.0)
    bbox = (76.95, 32.1, 77.4, 32.45)
    shape = (4, 4)

    def stats(self):
        return {"min_m": 1900.0, "max_m": 2100.0, "mean_m": 2000.0,
                "relief_m": 200.0, "median_m": 2000.0}

    def sample_bilinear(self, lon, lat):
        return np.full(np.size(lon), 2000.0)


class TestWithData:
    def test_terrain_question_is_answered_from_the_tool(self):
        g = GEoff({"terrain": _FakeTerrain()})
        a = g.answer("What elevation does the study area span?")
        assert a.answered
        assert "1900" in a.headline or "2100" in a.headline
        assert a.datasets

    def test_place_lookup_uses_known_places(self):
        pts = [{"name": "Rohtang Pass", "kind": "mountain_pass",
                "elevation_m": 3962.0, "position": [77.25, 32.37, 3962.0]}]
        g = GEoff({"terrain": _FakeTerrain(), "points": pts})
        a = g.answer("How high is Rohtang Pass?")
        assert a.answered and "3962" in a.headline

    def test_every_answer_carries_a_provenance_label(self):
        g = GEoff({"terrain": _FakeTerrain()})
        a = g.answer("How high is the terrain?")
        assert a.label and a.datasets

    def test_capabilities_report_what_is_missing(self):
        g = GEoff({"terrain": _FakeTerrain()})
        caps = {c["name"]: c for c in g.capabilities()}
        assert caps["terrain"]["ready"]
        assert not caps["snowfall_forecast"]["ready"]
        assert "snowfall" in caps["snowfall_forecast"]["needs"]


class TestSingleAgent:
    def test_there_is_exactly_one_agent_class(self):
        """The directive forbids a second agent. The pipelines GEoff
        coordinates are plain functions, not agents."""
        import geoff.intelligence as pkg

        agents = [n for n in dir(pkg)
                  if n[0].isupper() and n not in ("TOOLS", "Answer",
                                                  "ToolResult")]
        assert agents == ["GEoff"], agents

    def test_tools_are_functions_not_agents(self):
        for t in TOOLS.values():
            assert callable(t.run)
            assert not hasattr(t.run, "answer")
