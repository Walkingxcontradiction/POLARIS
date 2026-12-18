"""Contract, statistical-sanity and cross-application consistency tests for Kangri Core.

Run from ``backend/``::

    python -m unittest discover -s tests -v

They load the real engine once (about 3-20 s) and then exercise the HTTP API
through FastAPI's TestClient, so what is tested is exactly what both front
ends call.
"""
from __future__ import annotations

import json
import math
import os
import sys
import unittest
from statistics import NormalDist

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from fastapi.testclient import TestClient  # noqa: E402

from kangri_core import CORE_VERSION, SCHEMA_ID  # noqa: E402
from kangri_core.contracts import SOURCES  # noqa: E402
from main import STATE, app  # noqa: E402

RESEARCH = {"X-Kangri-Audience": "research"}
CITIZEN = {"X-Kangri-Audience": "citizen", "Origin": "https://kangrinav.vercel.app"}
RESEARCH_ORIGIN = {"X-Kangri-Audience": "research", "Origin": "https://kangrilab.vercel.app"}

def _all_keys(obj):
    """Every dict key anywhere in a JSON-like payload."""
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            out |= _all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _all_keys(v)
    return out


CONTRACT_KEYS = {
    "schema", "schema_version", "core_version", "model_version", "kind", "source",
    "source_label", "generated_at_utc", "artifact_generated_at_utc", "coverage",
    "assumptions", "uncertainty", "cached", "execution",
}
EXECUTION_KEYS = {
    "execution_id", "status", "mode", "computed", "cached", "model_version",
    "inputs_key", "computed_at_utc", "elapsed_ms",
}


def strip_contract(obj):
    """Payload without provenance / timing fields, for legacy-vs-v1 parity."""
    if isinstance(obj, dict):
        return {
            k: strip_contract(v) for k, v in obj.items()
            if k not in ("contract", "elapsed_ms", "load_seconds")
        }
    if isinstance(obj, list):
        return [strip_contract(v) for v in obj]
    return obj


def STATE_ENGINE():
    """The engine loaded by the running test app (for cold-instance store tests)."""
    return STATE["engine"]


class KangriCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.client = cls._ctx.__enter__()
        # The suite's default caller is the research surface, as KangriLAB is.
        cls.client.headers.update(RESEARCH)
        # Warm every cache once so later assertions on timing-independent facts hold.
        r = cls.client.get("/v1/health")
        assert r.status_code == 200, r.text

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    # ---------------------------------------------------------------- helpers
    def assertContract(self, payload, kind=None):
        self.assertIsInstance(payload, dict)
        c = payload.get("contract")
        self.assertIsInstance(c, dict, "missing contract block")
        self.assertTrue(CONTRACT_KEYS.issubset(c.keys()), f"contract keys: {sorted(c.keys())}")
        self.assertEqual(c["schema"], SCHEMA_ID)
        self.assertEqual(c["core_version"], CORE_VERSION)
        self.assertIn(c["source"], SOURCES)
        self.assertTrue(c["model_version"].startswith("stormlab-"), c["model_version"])
        if kind:
            self.assertEqual(c["kind"], kind)
        self.assertTrue(c["generated_at_utc"])
        self.assertIsInstance(c["assumptions"], list)
        ex = c["execution"]
        self.assertIsInstance(ex, dict, "missing execution metadata")
        self.assertTrue(EXECUTION_KEYS.issubset(ex.keys()), f"execution keys: {sorted(ex.keys())}")
        self.assertTrue(ex["execution_id"])
        self.assertIsInstance(ex["computed"], bool)
        self.assertIsInstance(ex["cached"], bool)
        self.assertEqual(ex["model_version"], c["model_version"])
        self.assertTrue(ex["mode"])
        return c

    def post(self, path, body=None, **kw):
        return self.client.post(path, json=body if body is not None else {}, **kw)

    # -------------------------------------------------------------- contracts
    def test_every_versioned_endpoint_carries_the_envelope(self):
        stress_body = {
            "n": 300, "seed": 5, "sobol_n": 64, "fragility_points": 5, "fragility_n": 64,
            "matrix": {"nx": 3, "ny": 3, "inner": 16},
        }
        gets = [
            ("/v1/health", "registry"), ("/v1/contracts", "registry"), ("/v1/meta", "meta"),
            ("/v1/forecast", "forecast"), ("/v1/situation", "situation"),
            ("/v1/terrain-grid", "terrain"), ("/v1/geo/terrain?lat=34.04897&lng=74.39212", "terrain"),
            ("/v1/hubs", "hubs"), ("/v1/surrogate", "surrogate"), ("/v1/model", "model"),
            ("/v1/validation", "validation"),
        ]
        for path, kind in gets:
            with self.subTest(path=path):
                r = self.client.get(path)
                self.assertEqual(r.status_code, 200, r.text[:300])
                self.assertContract(r.json(), kind)
                self.assertIn("X-Kangri-Core", r.headers)
                self.assertIn("X-Request-Id", r.headers)
        posts = [
            ("/v1/outlook", {"storm_params": {"precip_multiplier": 1.4}}, "outlook"),
            ("/v1/outlook/trace", {"storm_params": {}}, "surrogate"),
            ("/v1/simulate", {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": 25}, "simulate"),
            ("/v1/impact/places", {}, "impact"),
            ("/v1/stress", stress_body, "stress"),
            ("/v1/scenarios", {"name": "test scenario", "n": 200, "seed": 9}, "scenario"),
            ("/v1/scenarios/compare", {"a": {}, "b": {"storm_params": {"precip_multiplier": 2.0}}}, "scenario"),
        ]
        for path, body, kind in posts:
            with self.subTest(path=path):
                r = self.post(path, body)
                self.assertEqual(r.status_code, 200, r.text[:300])
                self.assertContract(r.json(), kind)

    def test_contract_catalogue_lists_all_modules_and_endpoints(self):
        c = self.client.get("/v1/contracts").json()
        self.assertEqual(c["schema"], SCHEMA_ID)
        self.assertEqual({m["id"] for m in c["modules"]},
                         {"weather", "snow", "network", "geospatial", "impact", "evaluation",
                          "validation", "scenarios"})
        self.assertGreaterEqual(len(c["endpoints"]), 20)
        self.assertIn("source", c["envelope"]["fields"])
        self.assertIn("assumptions", c["envelope"]["fields"])
        self.assertIn("execution", c["envelope"]["fields"])

    def test_hidden_constant_head_never_appears_in_any_response(self):
        bodies = [
            self.client.get("/v1/meta").text,
            self.client.get("/v1/model").text,
            self.client.get("/v1/situation").text,
            self.post("/v1/outlook", {}).text,
            self.post("/v1/outlook/trace", {}).text,
            self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212}).text,
            self.post("/v1/impact/places", {}).text,
            self.post("/v1/stress", {"n": 300, "seed": 2, "sobol_n": 64, "fragility_points": 5, "fragility_n": 64,
                                     "matrix": {"nx": 3, "ny": 3, "inner": 16}}).text,
            self.client.get("/v1/surrogate").text,
            self.client.get("/v1/validation").text,
            self.post("/v1/scenarios", {"name": "hidden head probe", "n": 200, "seed": 3}).text,
        ]
        for b in bodies:
            self.assertNotIn("n_over_4h", b)

    # ------------------------------------------------------- parity / legacy
    def test_versioned_and_legacy_paths_return_the_same_science(self):
        pairs = [
            ("/outlook", "/v1/outlook", {"storm_params": {"precip_multiplier": 1.7, "temperature_offset_c": -2}}),
            ("/simulate", "/v1/simulate", {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": 35}),
            ("/stress", "/v1/stress", {"n": 300, "seed": 4, "sobol_n": 64, "fragility_points": 5,
                                       "fragility_n": 64, "matrix": {"nx": 3, "ny": 3, "inner": 16}}),
        ]
        for legacy, v1, body in pairs:
            with self.subTest(path=v1):
                a = self.post(legacy, body)
                b = self.post(v1, body)
                self.assertEqual(a.status_code, 200)
                self.assertEqual(b.status_code, 200)
                self.assertEqual(strip_contract(a.json()), strip_contract(b.json()))
        for path_l, path_v in (("/meta", "/v1/meta"), ("/forecast", "/v1/forecast"),
                               ("/situation", "/v1/situation"), ("/hubs", "/v1/hubs")):
            with self.subTest(path=path_v):
                self.assertEqual(strip_contract(self.client.get(path_l).json()),
                                 strip_contract(self.client.get(path_v).json()))

    def test_deterministic_response_is_cached_on_second_call(self):
        self.client.get("/v1/forecast")
        second = self.client.get("/v1/forecast").json()
        self.assertTrue(second["contract"]["cached"])
        stats = self.client.get("/v1/health").json()["cache"]
        self.assertGreater(stats["hits"], 0)

    # ------------------------------------------------------ statistics sanity
    def test_stress_statistics_are_internally_consistent(self):
        body = {"n": 600, "seed": 11, "sobol_n": 256, "fragility_points": 7, "fragility_n": 96,
                "matrix": {"nx": 4, "ny": 4, "inner": 24}}
        r = self.post("/v1/stress", body)
        self.assertEqual(r.status_code, 200, r.text[:300])
        d = r.json()
        self.assertEqual(d["n"], 600)
        self.assertEqual(d["seed"], 11)

        # Ensemble quantiles are ordered; nothing is NaN.
        for k, v in d["ensemble"]["targets"].items():
            self.assertLessEqual(v["min"], v["q05"])
            self.assertLessEqual(v["q05"], v["q25"])
            self.assertLessEqual(v["q25"], v["q50"])
            self.assertLessEqual(v["q50"], v["q75"])
            self.assertLessEqual(v["q75"], v["q95"])
            self.assertLessEqual(v["q95"], v["max"])
            self.assertGreaterEqual(v["sd"], 0.0)
            self.assertTrue(all(math.isfinite(float(x)) for x in (v["mean"], v["sd"], v["q50"])))

        # Exceedances: Wilson interval inside [0,1] and contains the estimate.
        for e in d["ensemble"]["exceed"]:
            lo, hi = e["ci"]
            self.assertGreaterEqual(lo, 0.0)
            self.assertLessEqual(hi, 1.0)
            self.assertLessEqual(lo, e["p"] + 1e-9)
            self.assertGreaterEqual(hi, e["p"] - 1e-9)
            self.assertAlmostEqual(e["p"], e["count"] / d["n"], places=4)

        # Sobol indices bounded, total-effect dominates first-order, sums sensible.
        for out, v in d["sobol"]["outputs"].items():
            for f, s1 in v["s1"].items():
                self.assertGreaterEqual(s1, 0.0, (out, f))
                self.assertLessEqual(s1, 1.0, (out, f))
                self.assertGreaterEqual(v["st"][f], 0.0, (out, f))
                self.assertLessEqual(v["st"][f], 1.0, (out, f))
                self.assertGreaterEqual(v["st"][f] + 0.05, s1, (out, f))
            self.assertLessEqual(v["sum_s1"], v["sum_st"] + 0.15, out)
            # Monte Carlo estimators carry noise: an interaction-heavy output at N=256 can sum past 1.
            self.assertTrue(0.5 <= v["sum_st"] <= 1.7, (out, v["sum_st"]))
            for f, p in d["prcc"]["outputs"][out].items():
                self.assertLessEqual(abs(p), 1.0, (out, f))

        # GEV: positive scale, return levels non-decreasing with return period.
        for out, g in d["gev"]["outputs"].items():
            self.assertGreater(g["scale"], 0.0)
            vals = [g["return_levels"][str(T)]["value"] for T in d["gev"]["return_periods"]]
            self.assertTrue(all(v is not None for v in vals))
            for a, b in zip(vals, vals[1:]):
                self.assertLessEqual(a, b + 1e-6, out)
            if g["shape_ci"]:
                self.assertLessEqual(g["shape_ci"][0], g["shape_ci"][1])
            for pe in g["p_exceed"]:
                self.assertTrue(0.0 <= pe["empirical"] <= 1.0)
                self.assertTrue(0.0 <= pe["fitted"] <= 1.0)

        # Reliability: beta = -Phi^-1(p_fail), CI brackets it, design point valid.
        norm = NormalDist()
        for st in d["reliability"]["states"]:
            p = st["p_fail"]
            self.assertAlmostEqual(st["p_fail"], st["count"] / d["n"], places=4)
            if 0.0 < p < 1.0:
                self.assertAlmostEqual(st["beta"], -norm.inv_cdf(p), places=2)
                lo, hi = st["beta_ci"]
                self.assertLessEqual(lo, st["beta"] + 0.05)
                self.assertGreaterEqual(hi, st["beta"] - 0.05)
            else:
                self.assertIsNone(st["beta"])
            if st["design_point"]:
                dp = st["design_point"]
                self.assertGreater(dp["norm"], 0.0)
                for f, v in dp["levers"].items():
                    box = d["box"][f]
                    self.assertGreaterEqual(v, box["lo"] - 0.01)
                    self.assertLessEqual(v, box["hi"] + 0.01)
                total = math.sqrt(sum(x * x for x in dp["importance"].values()))
                self.assertAlmostEqual(total, 1.0, places=2)

        # Fragility curves and matrix shapes.
        fr = d["fragility"]
        self.assertEqual(len(fr["x"]), fr["points"])
        for sid, fs in fr["states"].items():
            self.assertEqual(len(fs["p"]), fr["points"])
            self.assertEqual(len(fs["ci_lo"]), fr["points"])
            for p, lo, hi in zip(fs["p"], fs["ci_lo"], fs["ci_hi"]):
                self.assertTrue(0.0 <= lo <= p + 1e-9 <= hi + 1e-9 <= 1.0)
        m = d["matrix"]
        self.assertEqual(len(m["cells"]), m["nx"] * m["ny"])
        for c in m["cells"]:
            for st in d["states"]:
                self.assertTrue(0.0 <= c[f"p_{st['id']}"] <= 1.0)

    def test_stress_is_seed_reproducible_and_seed_sensitive(self):
        a = self.post("/v1/stress", {"n": 300, "seed": 21, "sobol_n": 64, "fragility_points": 5,
                                     "fragility_n": 64, "matrix": {"nx": 3, "ny": 3, "inner": 16}}).json()
        b = self.post("/v1/stress", {"n": 300, "seed": 21, "sobol_n": 64, "fragility_points": 5,
                                     "fragility_n": 64, "matrix": {"nx": 3, "ny": 3, "inner": 16}}).json()
        c = self.post("/v1/stress", {"n": 300, "seed": 22, "sobol_n": 64, "fragility_points": 5,
                                     "fragility_n": 64, "matrix": {"nx": 3, "ny": 3, "inner": 16}}).json()
        self.assertEqual(a["ensemble"], b["ensemble"])
        self.assertEqual(a["reliability"], b["reliability"])
        self.assertNotEqual(a["ensemble"], c["ensemble"])

    def test_stress_wider_box_increases_access_failure_risk(self):
        narrow = self.post("/v1/stress", {"n": 400, "seed": 3, "band": {f: 0.05 for f in (
            "precip_multiplier", "temperature_offset_c", "humidity_offset_pct",
            "duration_multiplier", "orographic_gradient_pct_per_km")}}).json()
        wide = self.post("/v1/stress", {"n": 400, "seed": 3, "band": {
            "precip_multiplier": 0.9, "temperature_offset_c": 3.0, "humidity_offset_pct": 12.0,
            "duration_multiplier": 0.4, "orographic_gradient_pct_per_km": 20.0}}).json()
        self.assertLess(narrow["ensemble"]["targets"]["n_losing_access"]["sd"],
                        wide["ensemble"]["targets"]["n_losing_access"]["sd"])

    # --------------------------------------------- cross-application science
    def test_citizen_app_and_lab_receive_the_same_prediction(self):
        """KangriNAV and KangriLAB read one engine: their shared numbers match."""
        outlook = self.post("/v1/outlook", {}).json()
        pred = outlook["prediction"]
        # The primary valley outlook is the full road-network run over the 52
        # mapped settlements, not the surrogate.
        self.assertEqual(outlook["method"], "road_network")
        self.assertEqual(pred["loading_snow_cm"], 18.51)
        self.assertEqual(pred["n_losing_access"], 24)
        self.assertEqual(pred["n_settlements"], 52)
        self.assertFalse(outlook["fallback"]["used"])
        # The surrogate is kept beside it as a labelled emulator comparison.
        self.assertEqual(outlook["surrogate"]["method"], "surrogate")
        self.assertEqual(outlook["surrogate"]["prediction"]["loading_snow_cm"], 18.53)
        self.assertEqual(outlook["comparison"]["network_minus_surrogate"]["n_losing_access"], -1.1)

        # The citizen app's default depth comes from the same fresh-snow prediction.
        sim = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212}).json()
        self.assertAlmostEqual(float(sim["request"]["snowfall_cm"]), float(pred["loading_snow_cm"]), places=1)
        self.assertIn("full road-network outlook fresh snow", sim["contract"]["coverage"]["depth_source"])
        self.assertEqual(sim["valley_context"]["method"], "road_network")

        # The forecast-as-issued situation carries the same default outlook.
        sit = self.client.get("/v1/situation").json()
        so = (sit.get("outlook") or sit).get("prediction") if isinstance(sit.get("outlook") or sit, dict) else None
        if so:
            self.assertAlmostEqual(float(so["loading_snow_cm"]), float(pred["loading_snow_cm"]), places=1)
        market = next(p for p in sit["places"] if p["id"] == "market")
        direct = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212,
                                            "snowfall_cm": sit["lying_snow_cm"]}).json()
        self.assertAlmostEqual(float(market["snow_eta_min"]), float(direct["snow_eta_min"]), places=2)
        self.assertEqual(market["eta_mode"], direct["eta_mode"])

        # LAB geographical impact uses the same point simulation for each place.
        impact = self.post("/v1/impact/places", {"storm_params": {"precip_multiplier": 1.6}}).json()
        depth = impact["depth_cm"]
        self.assertAlmostEqual(depth, float(self.post("/v1/outlook", {"storm_params": {"precip_multiplier": 1.6}}).json()["prediction"]["loading_snow_cm"]), places=1)
        mk = next(p for p in impact["places"] if p["id"] == "market")
        mk_sim = self.post("/v1/simulate", {"lat": mk["lat"], "lng": mk["lng"], "snowfall_cm": depth}).json()
        self.assertAlmostEqual(float(mk["snow_eta_min"]), float(mk_sim["snow_eta_min"]), places=2)

    def test_model_evaluation_keeps_the_race_honest(self):
        mc = self.client.get("/v1/model").json()
        self.assertEqual(mc["selected_family"], "gradient boosting")
        self.assertEqual(mc["race"]["winner"], "gradient boosting")
        self.assertEqual(mc["race"]["runner_up"], "neural (MLP)")
        self.assertAlmostEqual(mc["race"]["winner_mean_heldout_r2"], 0.881, places=3)
        self.assertAlmostEqual(mc["race"]["runner_up_mean_heldout_r2"], 0.792, places=3)
        self.assertGreater(mc["race"]["margin"], 0)
        for c in mc["candidates"]:
            if c["selected"]:
                self.assertGreater(c["mean_heldout_r2"], 0.79)
            else:
                self.assertFalse(c["selected"])
        # Both candidates are still live: the trace compares them, the outlook stamps their spread.
        o = self.post("/v1/outlook", {}).json()
        self.assertIn("spread", o["contract"]["uncertainty"])
        t = self.post("/v1/outlook/trace", {}).json()
        self.assertEqual(set(t["candidate_predictions"].keys()), {"gradient boosting", "neural (MLP)"})
        self.assertIn("loading_snow_cm", t["candidate_predictions"]["neural (MLP)"])

    # --------------------------------------------------------------- scenarios
    def test_scenarios_are_reproducible_and_comparable(self):
        body = {"name": "Blizzard test", "storm_params": {"precip_multiplier": 2.2, "temperature_offset_c": -3},
                "n": 200, "seed": 13}
        a = self.post("/v1/scenarios", body).json()
        b = self.post("/v1/scenarios", {**body, "name": "Same spec, other name"}).json()
        self.assertTrue(a["id"].startswith("scn-"))
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(a["stress"]["reliability"], b["stress"]["reliability"])
        self.assertEqual(a["spec"]["storm_params"]["precip_multiplier"], 2.2)
        self.assertEqual(a["spec"]["seed"], 13)

        lst = self.client.get("/v1/scenarios").json()
        self.assertIn(a["id"], [s["id"] for s in lst["scenarios"]])
        got = self.client.get(f"/v1/scenarios/{a['id']}")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["id"], a["id"])

        cmp_ = self.post("/v1/scenarios/compare", {"a": {"storm_params": {}}, "b": {"storm_params": {"precip_multiplier": 2.0}}}).json()
        t = cmp_["targets"]
        self.assertAlmostEqual(t["loading_snow_cm"]["delta"], t["loading_snow_cm"]["b"] - t["loading_snow_cm"]["a"], places=2)
        self.assertGreater(t["loading_snow_cm"]["delta"], 0)
        self.assertGreater(t["n_losing_access"]["delta"], 0)
        same = self.post("/v1/scenarios/compare", {"a": {}, "b": {}}).json()
        self.assertTrue(all(v["delta"] == 0 for v in same["targets"].values()))
        by_id = self.post("/v1/scenarios/compare", {"a": a["id"], "b": {}}).json()
        self.assertEqual(by_id["a"]["id"], a["id"])

    # ---------------------------------------------------- audience boundary
    def test_research_surface_is_closed_to_citizens(self):
        """Citizen callers cannot reach LAB's experimental controls."""
        research_gets = ["/v1/model", "/v1/validation", "/v1/surrogate", "/v1/surrogate/structure",
                         "/v1/scenarios", "/v1/scenarios/scn-anything"]
        research_posts = [
            ("/v1/outlook", {}), ("/v1/outlook/trace", {}),
            ("/v1/stress", {"n": 200}), ("/v1/impact/places", {}),
            ("/v1/scenarios", {"n": 200}),
            ("/v1/scenarios/compare", {"a": {}, "b": {}}),
            ("/outlook", {}), ("/stress", {"n": 200}), ("/surrogate/trace", {}),
        ]
        for hdrs in (CITIZEN, {"X-Kangri-Audience": "citizen"},
                     {"X-Kangri-Audience": "research", "Origin": "https://kangrinav.vercel.app"},
                     {"X-Kangri-Audience": "research", "Origin": "https://example.com"}):
            for path in research_gets:
                with self.subTest(path=path, hdrs=hdrs):
                    r = self.client.get(path, headers=hdrs)
                    self.assertEqual(r.status_code, 403, r.text[:200])
                    self.assertEqual(r.headers.get("X-Kangri-Audience"), "citizen")
            for path, body in research_posts:
                with self.subTest(path=path, hdrs=hdrs):
                    r = self.post(path, body, headers=hdrs)
                    self.assertEqual(r.status_code, 403, r.text[:200])

        # A real research origin gets the research surface.
        # A caller with no audience header at all is a citizen.
        saved = self.client.headers.pop("x-kangri-audience", None)
        try:
            for path in research_gets:
                with self.subTest(path=path, hdrs="none"):
                    r = self.client.get(path)
                    self.assertEqual(r.status_code, 403, r.text[:200])
                    self.assertEqual(r.headers.get("X-Kangri-Audience"), "citizen")
            r = self.client.get("/v1/situation")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["contract"]["audience"], "citizen")
        finally:
            if saved is not None:
                self.client.headers["x-kangri-audience"] = saved

        r = self.client.get("/v1/model", headers=RESEARCH_ORIGIN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("X-Kangri-Audience"), "research")
        self.assertEqual(r.json()["contract"]["audience"], "research")

        # Citizen endpoints stay open to everyone (including no audience header).
        for path in ("/v1/health", "/v1/contracts", "/v1/meta", "/v1/forecast", "/v1/situation",
                     "/v1/terrain-grid", "/v1/geo/terrain?lat=34.04897&lng=74.39212", "/v1/hubs"):
            with self.subTest(path=path):
                r = self.client.get(path, headers=CITIZEN)
                self.assertEqual(r.status_code, 200, r.text[:200])
                self.assertEqual(r.headers.get("X-Kangri-Audience"), "citizen")
        r = self.client.get("/v1/model", headers={"X-Kangri-Audience": "research"})
        self.assertEqual(r.status_code, 200)  # CLI / tests: header alone, no origin

    def test_citizen_cannot_post_storm_lab_parameters(self):
        body = {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": 30,
                "storm_params": {"precip_multiplier": 2.2}}
        r = self.post("/v1/simulate", body, headers=CITIZEN)
        self.assertEqual(r.status_code, 403, r.text[:200])
        r = self.post("/simulate", body, headers=CITIZEN)
        self.assertEqual(r.status_code, 403, r.text[:200])
        r = self.post("/v1/simulate", body, headers=RESEARCH_ORIGIN)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()["contract"]["audience"], "research")

    def test_citizen_payload_is_a_projection_of_the_same_science(self):
        """NAV gets the same numbers without LAB's levers or diagnostics."""
        body = {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": 30}
        cit = self.post("/v1/simulate", body, headers=CITIZEN).json()
        res = self.post("/v1/simulate", body, headers=RESEARCH).json()
        # Same science fields.
        for k in ("snow_eta_min", "baseline_eta_min", "delay_min", "delay_multiplier", "eta_mode",
                  "vehicle_accessible", "citizen_impact"):
            self.assertEqual(cit.get(k), res.get(k), k)
        self.assertEqual(cit["snow_eta_min"], res["snow_eta_min"])
        self.assertEqual(cit["recommended_care"], res["recommended_care"])
        # Research-only keys are absent for the citizen, present for research.
        cit_keys = _all_keys(cit)
        res_keys = _all_keys(res)
        for key in ("candidates", "candidate_predictions", "storm_params", "params", "sobol", "prcc"):
            self.assertNotIn(key, cit_keys, key)
        self.assertNotIn("candidate_predictions", res_keys)
        self.assertIn("candidates", res_keys)
        self.assertIn("params", res_keys)
        # The outlook numbers the citizen card shows survive the projection.
        self.assertIn("prediction", cit["valley_context"])
        self.assertEqual(cit["valley_context"]["prediction"], res["valley_context"]["prediction"])
        self.assertIn("model", cit["valley_context"])
        # Contract states audience and whether this is forecast conditions or a what-if.
        c = cit["contract"]
        self.assertEqual(c["audience"], "citizen")
        self.assertTrue(c["hypothetical"])
        self.assertEqual(c["basis"], "user_what_if")

    def test_destination_routes_sos_to_the_nearest_hospital(self):
        site = {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": 31}
        care = self.post("/v1/simulate", site, headers=CITIZEN).json()
        self.assertEqual(care["destination"]["kind"], "care")
        self.assertEqual(care["destination"]["hub"]["id"], care["recommended_care"]["hub"]["id"])
        self.assertEqual(care["destination"]["route"]["route_coords"], care["care_route"]["route_coords"])

        sos = self.post("/v1/simulate", {**site, "destination": "hospital"}, headers=CITIZEN).json()
        self.assertContract(sos, kind="simulate")
        d = sos["destination"]
        self.assertEqual(d["kind"], "hospital")
        self.assertEqual(d["hub"]["type"], "Hospital")
        # The SOS destination is the nearest mapped Hospital by modelled travel
        # time; the best-place-for-care ranking is not changed by asking for it.
        self.assertEqual(d["hub"]["id"], sos["nearest_hospital"]["hub"]["id"])
        self.assertEqual(sos["recommended_care"]["hub"]["id"], care["recommended_care"]["hub"]["id"])
        self.assertLessEqual(d["snow_eta_min"], sos["nearest_hospital"]["snow_eta_min"])
        route = d["route"]
        self.assertGreaterEqual(len(route["route_coords"]), 2)
        self.assertEqual(len(route["route_legs"]), len(route["route_coords"]) - 1)
        self.assertEqual(route["route_coords"][-1], [site["lat"], site["lng"]])
        self.assertIn("no call", d["note"])
        self.assertEqual(sos["contract"]["basis"], care["contract"]["basis"])

        # A named medical facility id routes to that facility ...
        named = self.post("/v1/simulate", {**site, "destination": "hub-04"}, headers=CITIZEN).json()
        self.assertEqual(named["destination"]["kind"], "hub")
        self.assertEqual(named["destination"]["hub"]["id"], "hub-04")
        self.assertGreaterEqual(len(named["destination"]["route"]["route_coords"]), 2)

        # ... while a police post, an unknown id or an unknown destination word
        # fail cleanly instead of being offered as a place for care.
        hubs = self.client.get("/v1/hubs", headers=CITIZEN).json()["hubs"]
        police = next(h for h in hubs if h["type"] == "Police")
        r = self.post("/v1/simulate", {**site, "destination": police["id"]}, headers=CITIZEN)
        self.assertEqual(r.status_code, 422)
        self.assertIn("not a medical facility", r.json()["detail"])
        r = self.post("/v1/simulate", {**site, "destination": "hub-99"}, headers=CITIZEN)
        self.assertEqual(r.status_code, 422)
        self.assertIn("not a mapped facility id", r.json()["detail"])

    def test_nursing_home_is_never_the_nearest_hospital(self):
        hubs = self.client.get("/v1/hubs", headers=CITIZEN).json()["hubs"]
        nh = [h for h in hubs if "nursing home" in h["name"].lower()]
        self.assertTrue(nh)
        self.assertTrue(all(h.get("nursing_home") for h in nh))
        # The care ranking puts nursing homes last whatever the travel time,
        # and the nearest Hospital (SOS) is never a nursing home — even at the
        # point right beside Altaf Nursing Home, where it used to win.
        site = {"lat": 34.2065, "lng": 74.3412, "snowfall_cm": 5}
        sos = self.post("/v1/simulate", {**site, "destination": "hospital"}, headers=CITIZEN).json()
        self.assertEqual(sos["destination"]["kind"], "hospital")
        self.assertNotIn("nursing home", sos["destination"]["hub"]["name"].lower())
        self.assertEqual(sos["destination"]["hub"]["id"], sos["nearest_hospital"]["hub"]["id"])
        self.assertNotIn("nursing home", sos["nearest_hospital"]["hub"]["name"].lower())
        self.assertEqual(sos["nearest_hospital"]["type"], "Hospital")
        opts = sos["care_options"]
        tiers = [1 if o.get("nursing_home") else 0 for o in opts]
        self.assertEqual(tiers, sorted(tiers), "nursing homes must rank after every hospital/clinic")
        self.assertNotIn("nursing home", sos["recommended_care"]["hub"]["name"].lower())
        self.assertIn("nursing homes are not hospitals", sos["destination"]["note"])
        nh_opt = next((o for o in opts if o.get("nursing_home")), None)
        if nh_opt is not None:
            self.assertIn("lowest priority", nh_opt["capability"])
            self.assertIn("not a hospital", nh_opt["why"])
            self.assertEqual(nh_opt["penalty"]["capability_min"], 60.0)

    def test_forecast_conditions_and_what_ifs_are_labelled(self):
        sit = self.client.get("/v1/situation", headers=CITIZEN).json()
        self.assertEqual(sit["contract"]["audience"], "citizen")
        self.assertFalse(sit["contract"]["hypothetical"])
        self.assertEqual(sit["contract"]["basis"], "forecast_as_issued")
        sit_keys = _all_keys(sit)
        self.assertNotIn("params", sit_keys)
        self.assertNotIn("candidates", sit_keys)
        self.assertIn("prediction", sit["outlook"])

        fc = self.client.get("/v1/forecast", headers=CITIZEN).json()
        forecast_cm = round(float(fc["current"]["snow_depth_m"]) * 100.0)
        same = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": forecast_cm},
                         headers=CITIZEN).json()
        self.assertFalse(same["contract"]["hypothetical"])
        self.assertEqual(same["contract"]["basis"], "forecast_depth")
        deep = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": forecast_cm + 30},
                         headers=CITIZEN).json()
        self.assertTrue(deep["contract"]["hypothetical"])
        chains = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212, "snowfall_cm": forecast_cm,
                                            "has_chains": True}, headers=CITIZEN).json()
        self.assertTrue(chains["contract"]["hypothetical"])
        default = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212}, headers=CITIZEN).json()
        self.assertEqual(default["contract"]["basis"], "road_network_fresh_snow")
        self.assertFalse(default["contract"]["hypothetical"])
        # The citizen projection drops the research comparison block but keeps
        # the same valley outlook numbers and method label.
        self.assertIn("prediction", sit["outlook"])
        self.assertEqual(sit["outlook"]["method"], "road_network")
        self.assertNotIn("comparison", _all_keys(sit))
        self.assertNotIn("surrogate", _all_keys(sit))

    def test_contract_catalogue_declares_the_audience_of_every_endpoint(self):
        c = self.client.get("/v1/contracts", headers=CITIZEN).json()
        eps = c["endpoints"]
        self.assertTrue(all(e.get("audience") in ("citizen", "research") for e in eps))
        research_paths = {e["path"] for e in eps if e["audience"] == "research"}
        for p in ("/v1/stress", "/v1/scenarios", "/v1/scenarios/compare", "/v1/outlook",
                  "/v1/outlook/trace", "/v1/impact/places", "/v1/model", "/v1/validation", "/v1/surrogate"):
            self.assertIn(p, research_paths)
        citizen_paths = {e["path"] for e in eps if e["audience"] == "citizen"}
        for p in ("/v1/forecast", "/v1/situation", "/v1/simulate", "/v1/hubs", "/v1/geo/terrain"):
            self.assertIn(p, citizen_paths)
        self.assertIn("audience", c["envelope"]["fields"])
        self.assertIn("hypothetical", c["envelope"]["fields"])

    def test_citizen_bundle_never_references_research_endpoints(self):
        """Static check: KangriNAV's source only calls the citizen surface."""
        app_dir = os.path.join(os.path.dirname(BACKEND), "kangrinav-app", "src")
        self.assertTrue(os.path.isdir(app_dir), app_dir)
        joined = ""
        for name in os.listdir(app_dir):
            if name.endswith((".js", ".jsx")):
                with open(os.path.join(app_dir, name), encoding="utf-8") as fh:
                    joined += fh.read()
        for forbidden in ("/v1/stress", "/v1/scenarios", "/v1/outlook", "/v1/impact/places", "/v1/model",
                          "/v1/surrogate", "storm_params", "/stress", "/outlook"):
            self.assertNotIn(forbidden, joined, forbidden)
        self.assertIn("/v1/situation", joined)
        self.assertIn("/v1/simulate", joined)
        self.assertIn("x-kangri-audience", joined.lower())

    # ------------------------------------------------- hardening: validation / execution / persistence
    def test_validation_report_is_honest_and_compares_baselines(self):
        v = self.client.get("/v1/validation").json()
        self.assertTrue(v["available"])
        ids = [m["id"] for m in v["models"]]
        self.assertEqual(ids, ["constant", "ridge", "mlp", "boosted"])
        by = {m["id"]: m for m in v["models"]}
        # The fitted candidates beat the baselines on out-of-fold MAE; the
        # boosted trees beat the neural network (numbers baked from the table).
        self.assertLess(by["boosted"]["overall"]["mean_mae"], by["mlp"]["overall"]["mean_mae"])
        self.assertLess(by["mlp"]["overall"]["mean_mae"], by["ridge"]["overall"]["mean_mae"])
        self.assertLess(by["ridge"]["overall"]["mean_mae"], by["constant"]["overall"]["mean_mae"])
        self.assertEqual(v["dataset"]["n_rows"], 131)
        self.assertEqual(v["dataset"]["forecast_fingerprint"], "7ed4f21491c7b52e")
        # No fabricated observations: observational validation is explicitly not claimed.
        obs = v["observational_validation"]
        self.assertFalse(obs["available"])
        self.assertEqual(obs["status"], "not claimed")
        self.assertTrue(obs["what_would_close_it"])
        self.assertFalse(v["headline"]["independent_observations"])
        # Uncertainty taxonomy distinguishes what is available from what is not.
        tax = {t["type"]: t for t in v["uncertainty"]["taxonomy"]}
        self.assertTrue(tax["model_form"]["available"])
        self.assertTrue(tax["emulator_residual"]["available"])
        self.assertFalse(tax["input_data"]["available"])
        self.assertFalse(tax["measurement"]["available"])
        self.assertIn("loading_snow_cm", v["uncertainty"]["intervals_80pct_selected"])
        self.assertEqual(len(v["by_loading_stratum"]), 3)
        # Served from the baked artifact, not recomputed per request: the first
        # read may build the cache entry, every later read is a cache hit with
        # the same execution id (earlier tests may already have warmed it).
        ex = v["contract"]["execution"]
        self.assertEqual(ex["mode"], "validation_report_baked")
        second = self.client.get("/v1/validation").json()
        ex2 = second["contract"]["execution"]
        self.assertTrue(ex2["cached"])
        self.assertFalse(ex2["computed"])
        self.assertEqual(ex2["execution_id"], ex["execution_id"])
        self.assertLess(ex2.get("elapsed_ms", 0.0), 100.0)

    def test_full_network_outlook_and_labelled_surrogate_fallback(self):
        import kangri_core.network_model as nm
        o = self.post("/v1/outlook", {}).json()
        self.assertEqual(o["method"], "road_network")
        self.assertEqual(o["prediction"]["n_facilities"], 42)
        self.assertEqual(o["prediction"]["n_settlements"], 52)
        self.assertEqual(len(o["settlement_places"]), 52)
        self.assertIn("road_classes", o)
        self.assertEqual(o["contract"]["execution"]["mode"], "road_network_valley")

        # A lever setting not used by any other test: the first call reports a
        # real road-network computation, the second reports a cache hit.
        fresh = {"storm_params": {"precip_multiplier": 1.37, "temperature_offset_c": -0.6}}
        fo = self.post("/v1/outlook", fresh).json()
        fo2 = self.post("/v1/outlook", fresh).json()
        self.assertEqual(fo["method"], "road_network")
        self.assertTrue(fo["contract"]["execution"]["computed"])
        self.assertFalse(fo["contract"]["execution"]["cached"])
        self.assertGreater(fo["contract"]["execution"]["elapsed_ms"], 1.0)
        self.assertFalse(fo2["contract"]["execution"]["computed"])
        self.assertTrue(fo2["contract"]["execution"]["cached"])
        self.assertEqual(fo["contract"]["execution"]["execution_id"],
                         fo2["contract"]["execution"]["execution_id"])

        # When reference data is unavailable the surrogate is used, labelled.
        orig = nm.load_reference
        nm.load_reference = lambda d: None
        try:
            fb = self.post("/v1/outlook", {"storm_params": {"precip_multiplier": 1.27}}).json()
        finally:
            nm.load_reference = orig
        self.assertEqual(fb["method"], "surrogate_fallback")
        self.assertTrue(fb["fallback"]["used"])
        self.assertIn("not a road-network run", fb["fallback"]["label"])
        self.assertIn("unavailable", fb["method_label"].lower())
        self.assertEqual(fb["contract"]["execution"]["mode"], "surrogate_fallback_valley")
        self.assertEqual(fb["prediction"]["loading_snow_cm"], fb["surrogate"]["prediction"]["loading_snow_cm"])
        self.assertIsNone(fb["comparison"])
        # Point simulation with the fallback in force is labelled too.
        orig = nm.load_reference
        nm.load_reference = lambda d: None
        try:
            # Fresh key (point + lever setting) so a cached road-network
            # result from an earlier test cannot mask the fallback path.
            sim = self.post("/v1/simulate", {
                "lat": 34.05123, "lng": 74.38911, "snowfall_cm": None,
                "storm_params": {"precip_multiplier": 1.23},
            }).json()
        finally:
            nm.load_reference = orig
        self.assertEqual(sim["valley_context"]["method"], "surrogate_fallback")
        self.assertTrue(sim["valley_context"]["fallback"]["used"])
        self.assertIn("surrogate fallback", sim["contract"]["coverage"]["depth_source"])
        self.assertIn("fallback", sim["contract"]["coverage"]["depth_source"])

    def test_execution_metadata_reports_real_recomputation(self):
        body = {"storm_params": {"precip_multiplier": 1.9, "temperature_offset_c": -2}, "n": 200, "seed": 5}
        first = self.post("/v1/outlook", body).json()
        second = self.post("/v1/outlook", body).json()
        e1, e2 = first["contract"]["execution"], second["contract"]["execution"]
        self.assertTrue(e1["computed"])
        self.assertFalse(e1["cached"])
        self.assertFalse(e2["computed"])
        self.assertTrue(e2["cached"])
        self.assertEqual(e1["execution_id"], e2["execution_id"])
        self.assertEqual(e1["inputs_key"], e2["inputs_key"])
        self.assertEqual(e1["mode"], "road_network_valley")

        # A designed storm stress run recomputes when the levers change: the
        # second call reports computed=true even though the bench was used before.
        sb = {"storm_params": {"precip_multiplier": 2.2, "temperature_offset_c": -3},
              "n": 200, "seed": 11, "sobol_n": 64, "fragility_points": 5, "fragility_n": 64,
              "matrix": {"nx": 3, "ny": 3, "inner": 16}}
        a = self.post("/v1/stress", sb).json()
        b = self.post("/v1/stress", sb).json()
        c = self.post("/v1/stress", {**sb, "storm_params": {"precip_multiplier": 2.3, "temperature_offset_c": -3}}).json()
        self.assertTrue(a["contract"]["execution"]["computed"])
        self.assertEqual(a["contract"]["execution"]["mode"], "surrogate_stress_recomputed")
        self.assertFalse(b["contract"]["execution"]["computed"])
        self.assertTrue(b["contract"]["execution"]["cached"])
        self.assertTrue(c["contract"]["execution"]["computed"])
        self.assertFalse(c["contract"]["execution"]["cached"])
        self.assertNotEqual(a["contract"]["execution"]["inputs_key"], c["contract"]["execution"]["inputs_key"])

    def test_scenario_retrieval_survives_cold_instance_by_recomputation(self):
        from engine import GulmargEngine
        from kangri_core.scenarios import ScenarioStore
        from kangri_core.snow import SnowService

        body = {"name": "Cold-start probe", "storm_params": {"precip_multiplier": 1.8, "temperature_offset_c": -1},
                "n": 200, "seed": 4}
        rec = self.post("/v1/scenarios", body).json()
        sid = rec["id"]
        self.assertTrue(sid.startswith("scn-"))
        self.assertEqual(rec["persistence"]["retrieval"], "computed")
        self.assertEqual(rec["persistence"]["storage"], "instance_memory")
        self.assertEqual(rec["outlook"]["method"], "road_network")
        got = self.client.get(f"/v1/scenarios/{sid}").json()
        self.assertEqual(got["persistence"]["retrieval"], "instance_memory")
        self.assertEqual(got["contract"]["execution"]["computed"], False)

        # A brand-new store (a cold serverless instance) has no records...
        engine = STATE_ENGINE()
        cold = ScenarioStore(engine, SnowService(engine))
        self.assertEqual(cold.list(), [])
        # ...but the id encodes the canonical spec, so the same record can be
        # rebuilt deterministically, labelled recomputed_from_id (not storage).
        rebuilt = cold.get(sid)
        self.assertIsNotNone(rebuilt)
        self.assertEqual(rebuilt["id"], sid)
        self.assertEqual(rebuilt["spec"], rec["spec"])
        self.assertEqual(rebuilt["outlook"]["prediction"], rec["outlook"]["prediction"])
        self.assertEqual(rebuilt["stress"]["reliability"], rec["stress"]["reliability"])
        self.assertEqual(rebuilt["persistence"]["retrieval"], "recomputed_from_id")
        self.assertFalse(rebuilt["persistence"]["durable"])
        self.assertIn("recomputation, not persistent storage", rebuilt["persistence"]["note"])
        # The custom name is instance data and is not recoverable after a cold start.
        self.assertNotEqual(rebuilt["name"], rec["name"])
        # Malformed ids are simply unknown.
        self.assertIsNone(cold.get("scn-not-a-real-id"))
        self.assertEqual(self.client.get("/v1/scenarios/scn-not-a-real-id").status_code, 404)

        # Durability status is explicit and never claims persistence when unconfigured.
        lst = self.client.get("/v1/scenarios").json()
        self.assertIn("persistence", lst)
        self.assertFalse(lst["persistence"]["durable"])
        self.assertEqual(lst["persistence"]["backend"], "instance")

    def test_durable_store_adapter_round_trips_when_configured(self):
        from kangri_core.scenarios import DurableKV, ScenarioStore
        from kangri_core.snow import SnowService

        class FakeKV(DurableKV):
            def __init__(self):
                self.url = "https://kv.invalid"
                self.token = "test-token-not-a-secret"
                self.last_error = None
                self._degraded = False
                self.data = {}
                self.sets = {}

            def _cmd(self, *args):
                op = args[0]
                if op == "SET":
                    self.data[args[1]] = args[2]; return "OK"
                if op == "GET":
                    return self.data.get(args[1])
                if op == "SADD":
                    self.sets.setdefault(args[1], set()).add(args[2]); return 1
                if op == "SMEMBERS":
                    return sorted(self.sets.get(args[1], set()))
                raise AssertionError(op)

        engine = STATE_ENGINE()
        kv = FakeKV()
        store = ScenarioStore(engine, SnowService(engine), kv=kv)
        rec = store.create(storm_params={"precip_multiplier": 1.5}, name="Durable", n=200, seed=2)
        self.assertEqual(rec["persistence"]["backend"], "durable_kv")
        self.assertTrue(rec["persistence"]["durable"])
        # Another instance sharing the store retrieves the same record from it.
        other = ScenarioStore(engine, SnowService(engine), kv=kv)
        got = other.get(rec["id"])
        self.assertEqual(got["persistence"]["retrieval"], "durable_store")
        self.assertEqual(got["name"], "Durable")
        self.assertEqual(got["outlook"]["prediction"], rec["outlook"]["prediction"])
        self.assertEqual([r["id"] for r in other.list()], [rec["id"]])

    # ------------------------------------------------------- errors / inputs
    def test_invalid_requests_fail_cleanly(self):
        self.assertEqual(self.client.get("/v1/geo/terrain?lat=10&lng=10").status_code, 422)
        self.assertEqual(self.post("/v1/simulate", {"lat": 10, "lng": 10}).status_code, 422)
        self.assertEqual(self.post("/v1/impact/places", {"lat": 34.0}).status_code, 422)
        self.assertEqual(self.post("/v1/stress", {"n": 10}).status_code, 422)
        self.assertEqual(self.post("/v1/scenarios/compare", {"a": "scn-missing", "b": {}}).status_code, 404)
        self.assertEqual(self.client.get("/v1/scenarios/scn-missing").status_code, 404)
        # Unknown candidate falls back to the selected model rather than failing.
        fallback = self.post("/v1/outlook", {"model": "no-such-model"}).json()
        self.assertEqual(fallback["model"]["family"], "gradient boosting")
        # Unknown sampler falls back to Latin hypercube.
        st = self.post("/v1/stress", {"n": 200, "method": "bogus", "sobol_n": 64, "fragility_points": 5,
                                      "fragility_n": 64, "matrix": {"nx": 3, "ny": 3, "inner": 16}}).json()
        self.assertEqual(st["method"], "lhs")


if __name__ == "__main__":
    unittest.main(verbosity=2)
