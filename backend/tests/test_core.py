"""Contract, statistical-sanity and cross-application consistency tests for Kangri Core.

Run from ``backend/``::

    python -m unittest discover -s tests -v

They load the real engine once (about 3-20 s) and then exercise the HTTP API
through FastAPI's TestClient, so what is tested is exactly what both front
ends call.
"""
from __future__ import annotations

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
from main import app  # noqa: E402

CONTRACT_KEYS = {
    "schema", "schema_version", "core_version", "model_version", "kind", "source",
    "source_label", "generated_at_utc", "artifact_generated_at_utc", "coverage",
    "assumptions", "uncertainty", "cached",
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


class KangriCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.client = cls._ctx.__enter__()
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
                         {"weather", "snow", "geospatial", "impact", "evaluation", "scenarios"})
        self.assertGreaterEqual(len(c["endpoints"]), 18)
        self.assertIn("source", c["envelope"]["fields"])
        self.assertIn("assumptions", c["envelope"]["fields"])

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
        self.assertEqual(pred["loading_snow_cm"], 18.53)
        self.assertEqual(pred["n_losing_access"], 25.1)

        # The citizen app's default depth comes from the same fresh-snow prediction.
        sim = self.post("/v1/simulate", {"lat": 34.04897, "lng": 74.39212}).json()
        self.assertAlmostEqual(float(sim["request"]["snowfall_cm"]), float(pred["loading_snow_cm"]), places=1)
        self.assertIn("surrogate fresh-snow prediction", sim["contract"]["coverage"]["depth_source"])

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
